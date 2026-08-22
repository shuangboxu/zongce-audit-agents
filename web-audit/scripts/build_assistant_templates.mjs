import { spawn } from "node:child_process";
import path from "node:path";
import process from "node:process";
import { pathToFileURL } from "node:url";

const artifactModule = process.env.ARTIFACT_TOOL_MODULE;
if (!artifactModule) {
  throw new Error("ARTIFACT_TOOL_MODULE is required.");
}
const { FileBlob, SpreadsheetFile } = await import(pathToFileURL(artifactModule).href);

const root = process.cwd();
const sourceDir = path.join(root, "raw");
const outputDir = path.join(root, "backend", "app", "resources", "templates", "2025-v1");
const sourceTable2 = process.env.ASSISTANT_TABLE2_SOURCE || path.join(sourceDir, "source-table2.xlsx");

async function sanitizeTable2() {
  const input = await FileBlob.load(sourceTable2);
  const workbook = await SpreadsheetFile.importXlsx(input);
  const sheet = workbook.worksheets.getItem("Sheet1");
  sheet.getRange("A4:V200").clear({ applyTo: "contents" });
  sheet.getRange("V4").formulas = [["=SUM(O4,Q4,S4,U4)"]];
  const output = await SpreadsheetFile.exportXlsx(workbook);
  await output.save(path.join(outputDir, "table2.xlsx"));
}

async function finalizeTemplates() {
  const python = process.env.PYTHON_EXECUTABLE || (process.platform === "win32" ? "python" : "python3");
  await new Promise((resolve, reject) => {
    const child = spawn(python, [path.join(root, "scripts", "finalize_assistant_templates.py")], {
      cwd: root,
      stdio: "inherit",
    });
    child.on("error", reject);
    child.on("exit", (code) => code === 0 ? resolve() : reject(new Error(`Template finalization failed with exit code ${code}`)));
  });
}

if (!process.argv.includes("--repair-table1-validation")) {
  await sanitizeTable2();
}
// 表1直接从正式源模板脱敏，避免中间导入/导出丢失保护矩阵。
await finalizeTemplates();
