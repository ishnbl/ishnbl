// Server-side KaTeX renderer, called once per build by build.py.
//
// stdin:  JSON array of {tex, display}
// stdout: JSON array of {ok, html} or {ok: false, error}
//
// Needs `npm install katex`. If it isn't installed, build.py notices and
// falls back to shipping the KaTeX auto-render bundle on math pages instead.

const katex = require("katex");

let raw = "";
process.stdin.setEncoding("utf8");
process.stdin.on("data", (chunk) => (raw += chunk));
process.stdin.on("end", () => {
  let items;
  try {
    items = JSON.parse(raw);
  } catch (err) {
    process.stderr.write("katex-render: bad input JSON: " + err.message + "\n");
    process.exit(1);
  }

  const out = items.map((item) => {
    try {
      return {
        ok: true,
        html: katex.renderToString(item.tex, {
          displayMode: !!item.display,
          throwOnError: true,
          strict: false,
        }),
      };
    } catch (err) {
      return { ok: false, error: String((err && err.message) || err) };
    }
  });

  process.stdout.write(JSON.stringify(out));
});
