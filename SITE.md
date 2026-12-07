# Personal site

The public site is at [ishnbl.github.io/ishnbl](https://ishnbl.github.io/ishnbl/).
GitHub Pages uses **Settings → Pages → Build and deployment → Source → GitHub Actions**.
Each push to `main` runs **Build and deploy to Pages**. Its deployment job links to the published site.

Edit `index.html` to update the profile. The builder maintains the Writing list between the recent-post markers.

To publish a post, add a Markdown file in `posts/` with a title, date, and description in YAML front matter. The filename sets the blog URL. Push it to `main` and the workflow builds the article, writing index, and RSS feed.

To build locally:

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
npm install --no-save katex@0.16.22
.venv/bin/python build.py
```

Open `index.html` for the homepage or `blog/posttrainbench.html` for the audit. Source excerpts for its trajectory viewers are in `posts/posttrainbench-evidence.html`.
