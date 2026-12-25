"""Face detection, embedding, comparison, quality and head-pose estimation.

Three interchangeable backends are supported:

* ``opencv_sface`` (default): OpenCV YuNet detector + SFace 128-d embeddings.
  Apache-2.0 models, CPU friendly, no native compilation required.
* ``face_recognition``: dlib ResNet embeddings (needs dlib to be compiled).
* ``mediapipe``: detector plus a crude crop descriptor. Demo-grade only.

Templates are only comparable within the same provider and encoding version.
"""
from __future__ import annotations

import hashlib
import io
import logging
import os
import threading
import urllib.request
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Protocol, TypeVar

import numpy as np
from PIL import Image, ImageOps, UnidentifiedImageError

from .model_manifest import MODEL_FILES


logger = logging.getLogger(__name__)

OPENCV_PROVIDER = "opencv_sface"
DLIB_PROVIDER = "face_recognition"
MEDIAPIPE_PROVIDER = "mediapipe"
SUPPORTED_BACKENDS = {"auto", OPENCV_PROVIDER, "opencv", DLIB_PROVIDER, MEDIAPIPE_PROVIDER}

MAX_IMAGE_SIDE = 1280
MIN_FACE_WIDTH = 56
MIN_BRIGHTNESS = 40.0
MAX_BRIGHTNESS = 235.0
MIN_SHARPNESS = 12.0
FRONTAL_YAW_LIMIT = 0.32
TURN_DELTA_THRESHOLD = 0.09
TURN_IDENTITY_SIMILARITY = 0.22



class FaceServiceError(ValueError):
    """Base error for invalid or unusable face images."""


class InvalidImageError(FaceServiceError):
    pass


class FaceNotFoundError(FaceServiceError):
    pass


class MultipleFacesFoundError(FaceServiceError):
    pass


class FaceQualityError(FaceServiceError):
    def __init__(self, message: str, code: str) -> None:
        super().__init__(message)
        self.code = code


class FaceCandidate(Protocol):
    face_encoding: bytes


CandidateT = TypeVar("CandidateT", bound=FaceCandidate)


@dataclass(frozen=True)
class FaceQuality:
    face_width: int
    brightness: float
    sharpness: float
    detection_score: float | None = None


@dataclass(frozen=True)
class FaceResult:
    encoding: np.ndarray
    box: tuple[int, int, int, int]  # top, right, bottom, left
    provider: str
    image_width: int
    image_height: int
    yaw: float | None = None
    quality: FaceQuality | None = field(default=None, compare=False)


@dataclass(frozen=True)
class LivenessResult:
    passed: bool
    code: str
    message: str
    best_delta: float | None = None


# ---------------------------------------------------------------------------
# Image helpers
# ---------------------------------------------------------------------------

def _load_rgb(image_bytes: bytes) -> np.ndarray:
    if not image_bytes:
        raise InvalidImageError("The uploaded image is empty.")
    try:
        with Image.open(io.BytesIO(image_bytes)) as source:
            image = ImageOps.exif_transpose(source).convert("RGB")
            image.thumbnail((MAX_IMAGE_SIDE, MAX_IMAGE_SIDE))
            return np.asarray(image)
    except (UnidentifiedImageError, OSError) as exc:
        raise InvalidImageError("The upload is not a readable image.") from exc


def _crop(rgb: np.ndarray, box: tuple[int, int, int, int]) -> np.ndarray:
    top, right, bottom, left = box
    height, width = rgb.shape[:2]
    top, bottom = max(0, top), min(height, bottom)
    left, right = max(0, left), min(width, right)
    return rgb[top:bottom, left:right]


def measure_quality(
    rgb: np.ndarray, box: tuple[int, int, int, int], score: float | None = None
) -> FaceQuality:
    crop = _crop(rgb, box)
    if crop.size == 0:
        return FaceQuality(face_width=0, brightness=0.0, sharpness=0.0, detection_score=score)
    gray = np.asarray(Image.fromarray(crop).convert("L").resize((112, 112)), dtype=np.float32)
    # Variance of a 4-neighbour Laplacian: low values mean a blurry face.
    laplacian = (
        -4 * gray[1:-1, 1:-1]
        + gray[:-2, 1:-1]
        + gray[2:, 1:-1]
        + gray[1:-1, :-2]
        + gray[1:-1, 2:]
    )
    top, right, bottom, left = box
    return FaceQuality(
        face_width=int(right - left),
        brightness=round(float(gray.mean()), 2),
        sharpness=round(float(laplacian.var()), 2),
        detection_score=None if score is None else round(float(score), 4),
    )


def enforce_quality(quality: FaceQuality) -> None:
    if quality.face_width < MIN_FACE_WIDTH:
        raise FaceQualityError(
            "Your face is too small in the frame. Move closer to the camera.",
            "FACE_TOO_SMALL",
        )
    if quality.brightness < MIN_BRIGHTNESS:
        raise FaceQualityError(
            "The image is too dark. Face a window or turn on a light.", "FACE_TOO_DARK"
        )
    if quality.brightness > MAX_BRIGHTNESS:
        raise FaceQualityError(
            "The image is overexposed. Move away from direct light.", "FACE_OVEREXPOSED"
        )
    if quality.sharpness < MIN_SHARPNESS:
        raise FaceQualityError(
            "The image is too blurry. Hold still and try again.", "FACE_TOO_BLURRY"
        )


def estimate_yaw(
    eye_a: tuple[float, float], eye_b: tuple[float, float], nose: tuple[float, float]
) -> float | None:
    """Horizontal nose offset from the eye midpoint, in inter-eye distances.

    Computed in raw (unmirrored) image coordinates: positive values mean the nose
    points toward the right edge of the image, which is the subject's own left.
    """
    left_x, right_x = sorted((eye_a[0], eye_b[0]))
    inter_eye = right_x - left_x
    if inter_eye <= 1:
        return None
    midpoint = (left_x + right_x) / 2
    return round(float((nose[0] - midpoint) / inter_eye), 4)


def _keep_prominent(widths: list[float]) -> list[int]:
    """Indexes of faces at least a quarter the width of the largest one."""
    if not widths:
        return []
    largest = max(widths)
    return [index for index, width in enumerate(widths) if width >= largest * 0.25]


# ---------------------------------------------------------------------------
# OpenCV YuNet + SFace backend
# ---------------------------------------------------------------------------

def model_dir() -> Path:
    from .config import get_settings

    return get_settings().face_model_dir


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def ensure_models(directory: Path | None = None, *, download: bool = True) -> dict[str, Path]:
    """Return local model paths, downloading missing files when allowed."""
    directory = directory or model_dir()
    paths: dict[str, Path] = {}
    for key, (filename, url, expected) in MODEL_FILES.items():
        path = directory / filename
        if not path.is_file():
            if not download:
                raise FaceServiceError(f"Face model {filename} is not installed.")
            directory.mkdir(parents=True, exist_ok=True)
            partial = path.with_suffix(".part")
            logger.info("Downloading face model %s", filename)
            request = urllib.request.Request(url, headers={"User-Agent": "etherface-model-fetch"})
            with urllib.request.urlopen(request, timeout=120) as response, partial.open("wb") as out:
                while chunk := response.read(1 << 20):
                    out.write(chunk)
            actual = _sha256(partial)
            if expected and actual != expected:
                partial.unlink(missing_ok=True)
                raise FaceServiceError(f"Checksum mismatch for downloaded model {filename}.")
            partial.replace(path)
        paths[key] = path
    return paths


class _OpenCVEngine:
    def __init__(self, paths: dict[str, Path]) -> None:
        import cv2

        self.cv2 = cv2
        self.detector = cv2.FaceDetectorYN.create(
            str(paths["detector"]), "", (320, 320), 0.75, 0.3, 5000
        )
        self.recognizer = cv2.FaceRecognizerSF.create(str(paths["recognizer"]), "")
        self.lock = threading.Lock()

    def encode(self, rgb: np.ndarray, *, require_single: bool) -> FaceResult:
        cv2 = self.cv2
        bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
        height, width = bgr.shape[:2]
        with self.lock:
            self.detector.setInputSize((width, height))
            _, faces = self.detector.detect(bgr)
            if faces is None or len(faces) == 0:
                raise FaceNotFoundError("No face was found in the image.")
            prominent = _keep_prominent([float(face[2]) for face in faces])
            if require_single and len(prominent) != 1:
                raise MultipleFacesFoundError(
                    "Use an image containing exactly one clearly visible face."
                )
            face = max((faces[index] for index in prominent), key=lambda row: row[2] * row[3])
            aligned = self.recognizer.alignCrop(bgr, face)
            feature = self.recognizer.feature(aligned).reshape(-1).astype(np.float32)

        norm = float(np.linalg.norm(feature))
        if not norm:
            raise FaceNotFoundError("A face was detected, but an encoding could not be created.")
        x, y, w, h = (float(value) for value in face[:4])
        box = (
            max(0, int(y)),
            min(width, int(x + w)),
            min(height, int(y + h)),
            max(0, int(x)),
        )
        yaw = estimate_yaw(
            (float(face[4]), float(face[5])),
            (float(face[6]), float(face[7])),
            (float(face[8]), float(face[9])),
        )
        return FaceResult(
            encoding=feature / norm,
            box=box,
            provider=OPENCV_PROVIDER,
            image_width=width,
            image_height=height,
            yaw=yaw,
            quality=measure_quality(rgb, box, float(face[14])),
        )


_engine_lock = threading.Lock()
_engine: _OpenCVEngine | None = None


def _opencv_engine() -> _OpenCVEngine:
    global _engine
    if _engine is None:
        with _engine_lock:
            if _engine is None:
                try:
                    import cv2  # noqa: F401
                except ImportError as exc:
                    raise FaceServiceError("opencv-python-headless is not installed.") from exc
                _engine = _OpenCVEngine(ensure_models())
    return _engine


def _encode_with_opencv(rgb: np.ndarray, *, require_single: bool = False) -> FaceResult:
    return _opencv_engine().encode(rgb, require_single=require_single)


# ---------------------------------------------------------------------------
# dlib (face_recognition) backend
# ---------------------------------------------------------------------------

def _encode_with_face_recognition(
    rgb: np.ndarray, *, require_single: bool = False
) -> FaceResult | None:
    try:
        import face_recognition
    except ImportError:
        return None

    locations = face_recognition.face_locations(rgb, model="hog")
    if not locations:
        raise FaceNotFoundError("No face was found in the image.")
    prominent = _keep_prominent([float(item[1] - item[3]) for item in locations])
    if require_single and len(prominent) != 1:
        raise MultipleFacesFoundError(
            "Use an image containing exactly one clearly visible face."
        )

    box = max(
        (locations[index] for index in prominent),
        key=lambda item: (item[2] - item[0]) * (item[1] - item[3]),
    )
    encodings = face_recognition.face_encodings(rgb, [box])
    if not encodings:
        raise FaceNotFoundError("A face was detected, but an encoding could not be created.")

    yaw = None
    landmarks_fn = getattr(face_recognition, "face_landmarks", None)
    if landmarks_fn is not None:
        try:
            marks = landmarks_fn(rgb, [box])
            if marks:
                points = marks[0]
                left_eye = np.mean(points["left_eye"], axis=0)
                right_eye = np.mean(points["right_eye"], axis=0)
                nose = np.mean(points["nose_tip"], axis=0)
                yaw = estimate_yaw(tuple(left_eye), tuple(right_eye), tuple(nose))
        except (KeyError, ValueError, TypeError):
            yaw = None

    height, width = rgb.shape[:2]
    clean_box = tuple(int(value) for value in box)
    return FaceResult(
        encoding=np.asarray(encodings[0], dtype=np.float32),
        box=clean_box,
        provider=DLIB_PROVIDER,
        image_width=width,
        image_height=height,
        yaw=yaw,
        quality=measure_quality(rgb, clean_box),
    )


# ---------------------------------------------------------------------------
# MediaPipe backend (demo-grade descriptor)
# ---------------------------------------------------------------------------

def _fallback_descriptor(rgb: np.ndarray, box: tuple[int, int, int, int]) -> np.ndarray:
    top, right, bottom, left = box
    crop = Image.fromarray(rgb[top:bottom, left:right]).convert("L").resize((16, 8))
    descriptor = np.asarray(crop, dtype=np.float32).reshape(-1)
    descriptor -= float(descriptor.mean())
    norm = float(np.linalg.norm(descriptor))
    return descriptor / norm if norm else descriptor


def _encode_with_mediapipe(
    rgb: np.ndarray, *, require_single: bool = False
) -> FaceResult:
    try:
        import mediapipe as mp
    except ImportError as exc:
        raise FaceServiceError(
            "No face backend is installed. Install opencv-python-headless, face-recognition or mediapipe."
        ) from exc

    height, width = rgb.shape[:2]
    with mp.solutions.face_detection.FaceDetection(
        model_selection=1, min_detection_confidence=0.5
    ) as detector:
        output = detector.process(rgb)

    if not output.detections:
        raise FaceNotFoundError("No face was found in the image.")
    widths = [item.location_data.relative_bounding_box.width for item in output.detections]
    prominent = _keep_prominent(widths)
    if require_single and len(prominent) != 1:
        raise MultipleFacesFoundError(
            "Use an image containing exactly one clearly visible face."
        )

    detection = max(
        (output.detections[index] for index in prominent),
        key=lambda item: item.location_data.relative_bounding_box.width
        * item.location_data.relative_bounding_box.height,
    )
    relative = detection.location_data.relative_bounding_box
    left = max(0, int(relative.xmin * width))
    top = max(0, int(relative.ymin * height))
    right = min(width, int((relative.xmin + relative.width) * width))
    bottom = min(height, int((relative.ymin + relative.height) * height))
    if right <= left or bottom <= top:
        raise FaceNotFoundError("The detected face bounds were invalid.")

    yaw = None
    keypoints = detection.location_data.relative_keypoints
    if len(keypoints) >= 3:
        yaw = estimate_yaw(
            (keypoints[0].x * width, keypoints[0].y * height),
            (keypoints[1].x * width, keypoints[1].y * height),
            (keypoints[2].x * width, keypoints[2].y * height),
        )

    box = (top, right, bottom, left)
    return FaceResult(
        encoding=_fallback_descriptor(rgb, box),
        box=box,
        provider=MEDIAPIPE_PROVIDER,
        image_width=width,
        image_height=height,
        yaw=yaw,
        quality=measure_quality(rgb, box, float(detection.score[0]) if detection.score else None),
    )


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def configured_backend() -> str:
    preferred = os.getenv("FACE_BACKEND", "auto").strip().lower()
    if preferred == "opencv":
        preferred = OPENCV_PROVIDER
    if preferred not in SUPPORTED_BACKENDS:
        raise FaceServiceError(
            "FACE_BACKEND must be auto, opencv_sface, face_recognition, or mediapipe."
        )
    return preferred


@lru_cache(maxsize=1)
def _opencv_available() -> bool:
    try:
        _opencv_engine()
        return True
    except Exception as exc:  # noqa: BLE001 - any failure means "use another backend"
        logger.warning("OpenCV face backend unavailable: %s", exc)
        return False


def _dlib_available() -> bool:
    try:
        import face_recognition  # noqa: F401

        return True
    except ImportError:
        return False


def active_provider() -> str:
    """The provider new enrollments and logins will use."""
    preferred = configured_backend()
    if preferred != "auto":
        return preferred
    if _opencv_available():
        return OPENCV_PROVIDER
    if _dlib_available():
        return DLIB_PROVIDER
    return MEDIAPIPE_PROVIDER


def warm_up() -> str:
    """Load models eagerly so the first request is fast. Returns the active provider."""
    provider = active_provider()
    if provider == OPENCV_PROVIDER:
        _opencv_engine()
    return provider


def encode_face_with_box(
    image_bytes: bytes, *, require_single: bool = False, check_quality: bool = False
) -> FaceResult:
    rgb = _load_rgb(image_bytes)
    provider = active_provider()

    if provider == OPENCV_PROVIDER:
        result = _encode_with_opencv(rgb, require_single=require_single)
    elif provider == DLIB_PROVIDER:
        result = _encode_with_face_recognition(rgb, require_single=require_single)
        if result is None:
            raise FaceServiceError("face_recognition is selected but is not installed.")
    else:
        result = _encode_with_mediapipe(rgb, require_single=require_single)

    if check_quality and result.quality is not None:
        enforce_quality(result.quality)
    return result


def encode_face(image_bytes: bytes) -> np.ndarray:
    return encode_face_with_box(image_bytes).encoding


def serialize_encoding(encoding: np.ndarray) -> bytes:
    stream = io.BytesIO()
    np.save(stream, np.asarray(encoding, dtype=np.float32), allow_pickle=False)
    return stream.getvalue()


def deserialize_encoding(value: bytes) -> np.ndarray:
    return np.load(io.BytesIO(value), allow_pickle=False).astype(np.float32)


def template_fingerprint(value: bytes) -> str:
    """Short one-way digest of a stored template, used in the audit ledger."""
    return hashlib.sha256(value).hexdigest()[:16]


def face_model_version(provider: str) -> str:
    if provider == OPENCV_PROVIDER:
        return "yunet2023-sface2021-v1"
    if provider == DLIB_PROVIDER:
        return "dlib-128-v1"
    if provider == MEDIAPIPE_PROVIDER:
        return "mediapipe-crop-128-demo-v1"
    return f"{provider}-unknown"


def uses_cosine(provider: str) -> bool:
    return provider == OPENCV_PROVIDER


def match_threshold(provider: str) -> float:
    """Maximum distance accepted as a match for this provider."""
    if uses_cosine(provider):
        similarity = float(os.getenv("OPENCV_MATCH_SIMILARITY", "0.40"))
        return 1.0 - similarity
    from .config import get_settings

    return get_settings().face_match_tolerance


def face_distance(first: np.ndarray, second: np.ndarray, provider: str | None = None) -> float | None:
    left = np.asarray(first, dtype=np.float32)
    right = np.asarray(second, dtype=np.float32)
    if left.shape != right.shape:
        return None
    if provider is not None and uses_cosine(provider):
        return float(1.0 - float(np.dot(left, right)))
    return float(np.linalg.norm(left - right))


def similarity_from_distance(distance: float, provider: str) -> float:
    """Human-friendly similarity in [0, 1] (1 = identical)."""
    if uses_cosine(provider):
        value = 1.0 - distance
    elif provider == MEDIAPIPE_PROVIDER:
        value = 1.0 - (distance**2) / 2.0
    else:
        value = 1.0 - distance
    return round(max(0.0, min(1.0, value)), 4)


def find_best_match(
    query_encoding: np.ndarray,
    posts: list[CandidateT],
    tolerance: float | None = None,
    provider: str | None = None,
) -> tuple[CandidateT, float] | None:
    if tolerance is not None:
        threshold = tolerance
    elif provider is not None:
        threshold = match_threshold(provider)
    else:
        threshold = float(os.getenv("FACE_MATCH_TOLERANCE", "0.6"))
    candidates: list[tuple[CandidateT, float]] = []
    query = np.asarray(query_encoding, dtype=np.float32)

    for post in posts:
        stored = deserialize_encoding(post.face_encoding)
        distance = face_distance(query, stored, provider)
        if distance is None:
            continue
        candidates.append((post, distance))

    if not candidates:
        return None
    best = min(candidates, key=lambda item: item[1])
    return best if best[1] <= threshold else None


def evaluate_head_turn(
    straight: FaceResult, turns: list[FaceResult], direction: str
) -> LivenessResult:
    """Check that the subject turned their head the requested way between frames.

    A printed photo tilted or rotated in front of the camera keeps the nose in the
    same place relative to the eyes, so it cannot produce this yaw change.
    """
    if direction not in {"left", "right"}:
        return LivenessResult(False, "LIVENESS_INVALID", "Unknown liveness challenge.")
    if straight.yaw is None:
        return LivenessResult(
            False, "LIVENESS_UNSUPPORTED", "This face model cannot measure head pose."
        )
    if abs(straight.yaw) > FRONTAL_YAW_LIMIT:
        return LivenessResult(
            False,
            "LIVENESS_NOT_FRONTAL",
            "Look straight at the camera for the first photo.",
        )

    sign = 1.0 if direction == "left" else -1.0
    best_delta: float | None = None
    wrong_way = False
    changed_identity = False
    for turn in turns:
        if turn.yaw is None or turn.provider != straight.provider:
            continue
        delta = (turn.yaw - straight.yaw) * sign
        best_delta = delta if best_delta is None else max(best_delta, delta)
        if delta <= -TURN_DELTA_THRESHOLD:
            wrong_way = True
            continue
        if delta < TURN_DELTA_THRESHOLD:
            continue
        distance = face_distance(straight.encoding, turn.encoding, straight.provider)
        similarity = similarity_from_distance(distance, straight.provider) if distance is not None else 0.0
        if similarity < TURN_IDENTITY_SIMILARITY:
            changed_identity = True
            continue
        return LivenessResult(True, "LIVENESS_PASSED", "Head turn confirmed.", round(delta, 4))

    if changed_identity:
        return LivenessResult(
            False, "LIVENESS_FACE_CHANGED", "The face changed between photos.", best_delta
        )
    if wrong_way:
        return LivenessResult(
            False,
            "LIVENESS_WRONG_DIRECTION",
            f"You turned the other way. Turn your head to your {direction}.",
            best_delta,
        )
    return LivenessResult(
        False,
        "LIVENESS_NO_TURN",
        f"We could not see a head turn. Turn a little further to your {direction}.",
        best_delta,
    )
