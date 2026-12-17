// desktop/minigene-support.ts
import { existsSync, readFileSync, writeFileSync, renameSync, unlinkSync, lstatSync } from "node:fs";
import { createHash, randomUUID } from "node:crypto";
import { spawn } from "node:child_process";
import path from "node:path";
var preparing;
function restorePackedH3Support(resources) {
  const relative = "backend/genesis/runtime/resources/minigene-h3-support.zip";
  const destination = path.join(resources, relative);
  if (existsSync(destination)) return;
  const source = path.join(resources, "app.asar", "support", "minigene-h3-support.zip");
  if (!existsSync(source)) return;
  const metadata = JSON.parse(readFileSync(path.join(resources, "backend/genesis/runtime/resources/minigene-support.json"), "utf8"));
  if (metadata.schema_version !== 2 || metadata.archive !== relative || !/^[0-9a-f]{64}$/.test(metadata.sha256)) throw Error("H3 \uC2E4\uD589 \uC790\uB8CC\uC758 \uAD6C\uC131\uC744 \uD655\uC778\uD558\uC138\uC694.");
  for (let folder = path.dirname(destination); folder !== path.dirname(resources); folder = path.dirname(folder)) {
    if (lstatSync(folder).isSymbolicLink()) throw Error("\uC5F0\uACB0\uB41C H3 \uC9C0\uC6D0 \uACBD\uB85C\uB294 \uC0AC\uC6A9\uD560 \uC218 \uC5C6\uC2B5\uB2C8\uB2E4.");
    if (folder === path.dirname(folder)) throw Error("H3 \uC9C0\uC6D0 \uACBD\uB85C\uB97C \uD655\uC778\uD558\uC138\uC694.");
  }
  const data = readFileSync(source);
  if (data.length !== metadata.bytes || createHash("sha256").update(data).digest("hex") !== metadata.sha256) throw Error("H3 \uC2E4\uD589 \uC790\uB8CC\uC758 \uAC80\uC99D\uAC12\uC774 \uB2E4\uB985\uB2C8\uB2E4.");
  const temporary = destination + "." + randomUUID() + ".tmp";
  try {
    writeFileSync(temporary, data, { flag: "wx" });
    if (!existsSync(destination)) renameSync(temporary, destination);
  } finally {
    if (existsSync(temporary)) unlinkSync(temporary);
  }
}
function prepareMiniGeneSupport(resources, python) {
  restorePackedH3Support(resources);
  const code = path.join(resources, "backend/genesis/runtime/minigene_support.py");
  if (!existsSync(path.join(resources, "backend/genesis/runtime/resources/minigene-support.json"))) return Promise.resolve();
  return new Promise((resolve, reject) => {
    const child = spawn(python, ["-B", "-X", "utf8", code, "--resources", resources], { windowsHide: true, stdio: "ignore" });
    preparing = child;
    child.once("close", () => {
      if (preparing === child) preparing = void 0;
    });
    child.once("error", () => reject(new Error("MiniGene MiniMax \uC2E4\uD589 \uD30C\uC77C\uC744 \uC900\uBE44\uD558\uC9C0 \uBABB\uD588\uC2B5\uB2C8\uB2E4.")));
    child.once("exit", (code2) => code2 === 0 ? resolve() : reject(new Error("MiniGene MiniMax \uC2E4\uD589 \uC790\uB8CC\uB97C \uD655\uC778\uD55C \uB4A4 \uC571\uC744 \uB2E4\uC2DC \uC2E4\uD589\uD558\uC138\uC694.")));
  });
}
async function stopMiniGeneSupport() {
  const child = preparing;
  if (!child) return;
  const stopped = new Promise((resolve) => child.once("close", () => resolve()));
  child.kill();
  await stopped;
}
export {
  prepareMiniGeneSupport,
  stopMiniGeneSupport
};
