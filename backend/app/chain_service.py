"""Access to the ContentRegistry contract.

Modes (CHAIN_MODE):

* ``rpc``: an external node (local Hardhat or a public testnet such as Polygon Amoy).
  On dev chains with unlocked accounts the contract is deployed automatically.
* ``embedded``: an in-process EVM (py-evm via eth-tester). Zero setup, but its
  state lives in memory and is reset whenever the server restarts.
* ``auto`` (default): use ``rpc`` when the node is reachable, otherwise ``embedded``.
* ``off``: blockchain features are disabled.
"""
from __future__ import annotations

import json
import logging
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from web3 import Web3
from web3.contract import Contract
from web3.exceptions import ContractLogicError, TransactionNotFound

from .config import Settings, get_settings


logger = logging.getLogger(__name__)

BUNDLED_ARTIFACT = Path(__file__).resolve().parent / "contracts" / "ContentRegistry.json"
ZERO_ADDRESS = "0x0000000000000000000000000000000000000000"

KNOWN_NETWORKS = {
    1: "Ethereum Mainnet",
    137: "Polygon PoS",
    31337: "Hardhat Local",
    80002: "Polygon Amoy Testnet",
    84532: "Base Sepolia Testnet",
    11155111: "Ethereum Sepolia Testnet",
    131277322940537: "Embedded EVM",
}

EXPLORERS = {
    80002: "https://amoy.polygonscan.com/tx/{tx}",
    84532: "https://sepolia.basescan.org/tx/{tx}",
    11155111: "https://sepolia.etherscan.io/tx/{tx}",
}


class ChainServiceError(RuntimeError):
    pass


class HashAlreadyRegisteredError(ChainServiceError):
    pass


@dataclass(frozen=True)
class RegisteredHash:
    submitter: str
    timestamp: int
    metadata_uri: str


@dataclass(frozen=True)
class ChainInfo:
    mode: str
    connected: bool
    network: str | None
    chain_id: int | None
    contract_address: str | None
    persistent: bool
    detail: str | None = None


def load_bundled_artifact() -> dict[str, Any]:
    return json.loads(BUNDLED_ARTIFACT.read_text(encoding="utf-8"))


class ChainService:
    def __init__(
        self,
        settings: Settings | None = None,
        *,
        web3: Web3 | None = None,
        mode: str = "rpc",
    ) -> None:
        self.settings = settings or get_settings()
        self.mode = mode
        self.web3 = web3 or Web3(
            Web3.HTTPProvider(self.settings.rpc_url, request_kwargs={"timeout": 15})
        )
        self._artifact: dict[str, Any] | None = None
        self._contract: Contract | None = None
        self._chain_id: int | None = None
        self.lock = threading.RLock()

    # -- setup -------------------------------------------------------------

    def _load_artifact(self) -> dict[str, Any]:
        if self._artifact is not None:
            return self._artifact
        path = Path(self.settings.chain_artifact_path)
        if self.mode == "rpc" and path.is_file():
            try:
                self._artifact = json.loads(path.read_text(encoding="utf-8"))
                return self._artifact
            except (json.JSONDecodeError, OSError) as exc:
                raise ChainServiceError("The contract deployment artifact is invalid.") from exc
        self._artifact = {**load_bundled_artifact(), "address": None}
        return self._artifact

    def _has_code(self, address: str) -> bool:
        try:
            return len(self.web3.eth.get_code(Web3.to_checksum_address(address))) > 0
        except (OSError, ValueError):
            return False

    def _deploy(self) -> str:
        """Deploy the bundled contract using an unlocked account (dev chains only)."""
        bundled = load_bundled_artifact()
        if self.settings.private_key and self.mode == "rpc":
            raise ChainServiceError(
                "No contract is deployed on this network. Deploy it with "
                "`npm run deploy:amoy` in chain/ and set CONTRACT_ADDRESS."
            )
        accounts = self.web3.eth.accounts
        if not accounts:
            raise ChainServiceError("The RPC exposes no unlocked account to deploy the contract.")
        factory = self.web3.eth.contract(abi=bundled["abi"], bytecode=bundled["bytecode"])
        tx_hash = factory.constructor().transact({"from": accounts[0]})
        receipt = self.web3.eth.wait_for_transaction_receipt(tx_hash, timeout=60)
        address = str(receipt["contractAddress"])
        logger.info("Deployed ContentRegistry at %s (%s mode)", address, self.mode)
        if self.mode == "rpc":
            path = Path(self.settings.chain_artifact_path)
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                payload = {
                    "address": address,
                    "abi": bundled["abi"],
                    "chainId": int(self.web3.eth.chain_id),
                }
                path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
            except OSError:
                logger.warning("Could not cache deployment artifact at %s", path)
        return address

    @property
    def contract(self) -> Contract:
        with self.lock:
            if self._contract is None:
                if not self.web3.is_connected():
                    raise ChainServiceError(
                        f"Could not connect to the blockchain RPC at {self.settings.rpc_url}."
                    )
                artifact = self._load_artifact()
                address = self.settings.contract_address if self.mode == "rpc" else None
                address = address or artifact.get("address")
                if not address or not self._has_code(address):
                    address = self._deploy()
                self._contract = self.web3.eth.contract(
                    address=Web3.to_checksum_address(address), abi=artifact["abi"]
                )
            return self._contract

    @property
    def contract_address(self) -> str:
        return str(self.contract.address)

    @property
    def chain_id(self) -> int:
        if self._chain_id is None:
            self._chain_id = int(self.web3.eth.chain_id)
        return self._chain_id

    @property
    def network_name(self) -> str:
        if self.mode == "embedded":
            return "Embedded EVM (in-memory)"
        if self.settings.chain_network_name:
            return self.settings.chain_network_name
        return KNOWN_NETWORKS.get(self.chain_id, f"Chain {self.chain_id}")

    @property
    def persistent(self) -> bool:
        return self.mode == "rpc" and self.chain_id != 31337

    def info(self) -> ChainInfo:
        try:
            address = self.contract_address
            return ChainInfo(
                mode=self.mode,
                connected=True,
                network=self.network_name,
                chain_id=self.chain_id,
                contract_address=address,
                persistent=self.persistent,
            )
        except ChainServiceError as exc:
            return ChainInfo(
                mode=self.mode,
                connected=False,
                network=None,
                chain_id=None,
                contract_address=None,
                persistent=False,
                detail=str(exc),
            )

    # -- contract calls ----------------------------------------------------

    def _sender(self) -> str:
        if self.settings.private_key and self.mode == "rpc":
            return self.web3.eth.account.from_key(self.settings.private_key).address
        accounts = self.web3.eth.accounts
        if not accounts:
            raise ChainServiceError(
                "The RPC exposes no unlocked account. Configure PRIVATE_KEY for this network."
            )
        return accounts[0]

    def register_hash(self, content_hash: bytes, metadata_uri: str) -> Any:
        if len(content_hash) != 32:
            raise ChainServiceError("content_hash must be exactly 32 bytes.")
        with self.lock:
            existing = self.verify_hash(content_hash)
            if existing is not None:
                raise HashAlreadyRegisteredError("This content hash is already registered.")

            sender = self._sender()
            function = self.contract.functions.registerHash(content_hash, metadata_uri)
            try:
                if self.settings.private_key and self.mode == "rpc":
                    transaction = function.build_transaction(
                        {
                            "from": sender,
                            "nonce": self.web3.eth.get_transaction_count(sender),
                            "chainId": self.chain_id,
                            "gas": function.estimate_gas({"from": sender}),
                            "maxFeePerGas": self.web3.eth.gas_price * 2,
                            "maxPriorityFeePerGas": self.web3.to_wei(30, "gwei")
                            if self.chain_id in {137, 80002}
                            else self.web3.to_wei(1, "gwei"),
                        }
                    )
                    signed = self.web3.eth.account.sign_transaction(
                        transaction, self.settings.private_key
                    )
                    tx_hash = self.web3.eth.send_raw_transaction(signed.raw_transaction)
                else:
                    tx_hash = function.transact({"from": sender})
                return self.web3.eth.wait_for_transaction_receipt(tx_hash, timeout=120)
            except ContractLogicError as exc:
                if "HashAlreadyRegistered" in str(exc):
                    raise HashAlreadyRegisteredError(
                        "This content hash is already registered."
                    ) from exc
                raise ChainServiceError(f"The contract rejected the transaction: {exc}") from exc
            except (OSError, TransactionNotFound, ValueError) as exc:
                raise ChainServiceError(f"Blockchain transaction failed: {exc}") from exc

    def verify_hash(self, content_hash: bytes) -> RegisteredHash | None:
        if len(content_hash) != 32:
            raise ChainServiceError("content_hash must be exactly 32 bytes.")
        with self.lock:
            try:
                submitter, timestamp, metadata_uri = self.contract.functions.verifyHash(
                    content_hash
                ).call()
            except (OSError, ValueError, ContractLogicError) as exc:
                raise ChainServiceError(f"Could not read from the blockchain: {exc}") from exc
        if int(timestamp) == 0 or submitter == ZERO_ADDRESS:
            return None
        return RegisteredHash(
            submitter=submitter,
            timestamp=int(timestamp),
            metadata_uri=metadata_uri,
        )

    def has_transaction(self, tx_hash: str) -> bool:
        """Whether the connected chain knows this transaction."""
        with self.lock:
            try:
                self.web3.eth.get_transaction(tx_hash)
            except TransactionNotFound:
                return False
            except (OSError, ValueError) as exc:
                raise ChainServiceError(f"Could not read from the blockchain: {exc}") from exc
        return True


def _embedded_web3() -> Web3:
    try:
        from web3 import EthereumTesterProvider
    except ImportError as exc:  # pragma: no cover - depends on optional extra
        raise ChainServiceError("eth-tester is not installed; embedded chain unavailable.") from exc
    return Web3(EthereumTesterProvider())


_service_lock = threading.Lock()
_service: ChainService | None = None


def _build_service(settings: Settings) -> ChainService:
    mode = settings.chain_mode
    if mode == "off":
        raise ChainServiceError("Blockchain features are disabled (CHAIN_MODE=off).")
    if mode in {"rpc", "auto"}:
        candidate = ChainService(settings, mode="rpc")
        try:
            if candidate.web3.is_connected():
                _ = candidate.contract  # resolves or deploys the contract
                return candidate
            if mode == "rpc":
                raise ChainServiceError(
                    f"Could not connect to the blockchain RPC at {settings.rpc_url}."
                )
        except ChainServiceError:
            if mode == "rpc":
                raise
            logger.warning("RPC chain unavailable, falling back to the embedded EVM.")
        except Exception:  # noqa: BLE001 - network stacks raise many error types
            if mode == "rpc":
                raise
            logger.warning("RPC chain unavailable, falling back to the embedded EVM.", exc_info=True)
    service = ChainService(settings, web3=_embedded_web3(), mode="embedded")
    _ = service.contract
    return service


def get_chain_service() -> ChainService:
    """Process-wide chain service, created on first use."""
    global _service
    if _service is None:
        with _service_lock:
            if _service is None:
                _service = _build_service(get_settings())
    return _service


def reset_chain_service() -> None:
    global _service
    with _service_lock:
        _service = None


def chain_info() -> ChainInfo:
    settings = get_settings()
    try:
        return get_chain_service().info()
    except ChainServiceError as exc:
        return ChainInfo(
            mode=settings.chain_mode,
            connected=False,
            network=None,
            chain_id=None,
            contract_address=None,
            persistent=False,
            detail=str(exc),
        )


def explorer_url(tx_hash: str, chain_id: int) -> str | None:
    template = EXPLORERS.get(chain_id)
    return template.format(tx=tx_hash) if template else None
