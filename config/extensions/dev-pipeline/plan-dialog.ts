import type { ExtensionContext } from "@earendil-works/pi-coding-agent";

/** Pi's fullscreen editor dock clips tall confirm dialogs. Page the plaintext in TUI. */
export async function confirmPlan(ctx: ExtensionContext, title: string, message: string, signal?: AbortSignal): Promise<boolean> {
  if (ctx.mode !== "tui") return ctx.ui.confirm(title, message, { signal });
  const { Text, matchesKey } = await import("@earendil-works/pi-tui");
  if (signal?.aborted) return false;
  return ctx.ui.custom<boolean>((tui, theme, _keys, done) => {
    let page = 0;
    let last = 0;
    let readable = false;
    const body = new Text(message, 1, 0);
    const help = new Text("↑/↓: страницы · Esc: отмена\nEnter: подтвердить на последней странице", 1, 0);
    const cancel = () => done(false);
    if (signal?.aborted) queueMicrotask(cancel);
    else signal?.addEventListener("abort", cancel, { once: true });

    return {
      render(width: number) {
        const height = tui.terminal.rows - 2; // overlay margins
        readable = width >= 24 && height >= 8;
        if (!readable) {
          return new Text("Увеличь терминал · Esc: отмена", 0, 0).render(width).slice(0, Math.max(1, height));
        }
        const lines = body.render(width);
        const footer = help.render(width);
        const size = height - footer.length - 1;
        last = Math.ceil(lines.length / size) - 1;
        page = Math.min(page, last);
        return [
          theme.bold(` План · ${page + 1}/${last + 1}`),
          ...lines.slice(page * size, (page + 1) * size),
          ...footer,
        ];
      },
      handleInput(data: string) {
        if (matchesKey(data, "escape")) return cancel();
        if (!readable) return;
        if (matchesKey(data, "enter") && page === last) done(true);
        else if (matchesKey(data, "up")) page = Math.max(0, page - 1);
        else if (matchesKey(data, "down")) page = Math.min(last, page + 1);
        tui.requestRender();
      },
      invalidate() {},
      dispose() { signal?.removeEventListener("abort", cancel); },
    };
  }, { overlay: true, overlayOptions: { width: "100%", margin: 1 } });
}
