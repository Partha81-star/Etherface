// Copies the compiled ContentRegistry ABI + bytecode into the backend so the API
// can deploy the contract itself (embedded EVM or a fresh local node).
// Run after changing the contract: `npm run compile && npm run export-artifact`.
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const source = path.resolve(__dirname, "../artifacts/contracts/ContentRegistry.sol/ContentRegistry.json");
const destination = path.resolve(__dirname, "../../backend/app/contracts/ContentRegistry.json");

const artifact = JSON.parse(fs.readFileSync(source, "utf8"));
const bundled = {
  contractName: artifact.contractName,
  sourceName: artifact.sourceName,
  abi: artifact.abi,
  bytecode: artifact.bytecode,
};
fs.mkdirSync(path.dirname(destination), { recursive: true });
fs.writeFileSync(destination, `${JSON.stringify(bundled, null, 2)}\n`);
console.log(`Exported ContentRegistry artifact to ${path.relative(process.cwd(), destination)}`);
