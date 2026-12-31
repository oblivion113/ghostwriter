// Managed by Ghostwriter (Pi prompt integration).
import { spawn } from "node:child_process";
import { once } from "node:events";
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { CustomEditor, type ExtensionAPI } from "@earendil-works/pi-coding-agent";
import type { EditorComponent, TUI } from "@earendil-works/pi-tui";

async function editPrompt(tui: TUI, editor: EditorComponent) {
  const original = editor.getExpandedText?.() ?? editor.getText();
  const directory = mkdtempSync(join(tmpdir(), "pi-editor-"));
  try {
    const file = join(directory, "prompt.md");
    writeFileSync(file, original, { mode: 0o600 });
    tui.stop();
    try {
      const child = spawn("ghostwriter-pi", [file], { stdio: "inherit" });
      const [code, signal] = await once(child, "close");
      if (code !== 0) throw new Error(`ghostwriter-pi exited with ${signal ?? code}`);
      const edited = readFileSync(file, "utf8");
      if (edited !== original) editor.setText(edited);
    } finally {
      tui.start();
      tui.requestRender(true);
    }
  } finally {
    rmSync(directory, { recursive: true, force: true });
  }
}

export default function (pi: ExtensionAPI) {
  pi.on("session_start", (_event, ctx) => {
    if (ctx.mode !== "tui") return;
    const previous = ctx.ui.getEditorComponent?.();
    ctx.ui.setEditorComponent((tui, theme, keys) => {
      const editor = previous?.(tui, theme, keys) ??
        new CustomEditor(tui, theme, keys, { embedWorkingStatus: true });
      // Only the main prompt receives this handler. Dialogs keep Pi's external editor.
      const handleInput = editor.handleInput.bind(editor);
      editor.handleInput = (data) => {
        if (!keys.matches(data, "app.editor.external")) return handleInput(data);
        void editPrompt(tui, editor).catch(error => ctx.ui.notify(`Ghostwriter: ${error}`, "error"));
      };
      return editor;
    });
  });
}
