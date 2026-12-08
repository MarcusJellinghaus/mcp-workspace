# Reference projects

How the reference tools read a reference project, and what to expect. Features and configuration are in the [README](../README.md#reference-projects).

## Reading at origin/\<default\>

`read_reference_file`, `list_reference_directory` and `search_reference_files` return the reference project's upstream default branch, not its working tree:

- **Ref**: `origin/HEAD`, else `origin/main`, else `origin/master`.
- **Auto-fetch**: before a read, `git fetch origin` runs if the last fetch is older than `--reference-fetch-interval-minutes` (default 15; `0` = off). A fresh clone counts as a fetch. `git(..., reference_name=...)` uses the same auto-fetch.
- **Notes**: a normal result looks like a plain read. A note is added only when the fetch failed (`[reference <name>: fetch failed (<reason>) — read origin/main @ <sha>]`, then the last fetched state is read), or when a git repository has no `origin` or no usable default branch (`[reference <name>: no usable origin default branch — read the local folder]`). `read_reference_file` puts the note on its own line after the content, `list_reference_directory` as the last entry, `search_reference_files` under a `freshness` key.
- **Tracked content only**: at the ref, untracked and gitignored local files do not exist; tracked files matching `.gitignore` are visible.
- **Plain folders**: a folder that is not a git repository is read as-is, with no note, and the local gitignore rules and `.mcp-file-access` apply as for the main project.
- **Other refs and history**: `git(command="show", args=["<ref>:<path>"], reference_name=...)` reads a file at any ref; `git(command="log", args=["-S<text>", "origin/main"], reference_name=...)` finds the commits that added or removed a string.

## Copying files into the workspace

`copy_reference_files(reference_name, files, dry_run=False, overwrite=False, ref=None)` copies `{source, destination}` items from a reference project into the workspace. It writes only workspace destinations; the reference project stays read-only.

- **One commit**: every source is read at the same commit — `origin/<default>` (auto-fetched as above) or `ref`. The result's `ref` and `commit` name it.
- **Checkout semantics**: each destination gets the bytes `git checkout` of the workspace would write for that blob at that path: the workspace's `.gitattributes`, `core.autocrlf` and `core.eol` decide line endings. A destination whose bytes differ only in line endings, but which hashes to the same blob, is `identical`, with a note. `.gitattributes` items are written first, so the rest of the batch is rendered with them.
- **Refusals**: a destination with a `filter=` attribute (its content would pass through the workspace's smudge filter), a symlink or directory destination, one with conflict stages, a duplicate within the call, one inside a reference project folder, and one `.mcp-file-access` makes read-only are refused. Sources that are missing, directories, symlinks or submodules are refused. A refusal or failure affects only its own item.
- **Overwrite**: a destination whose content or mode differs is refused unless `overwrite=True`.
- **Executable bit and staging**: the destination gets the source's mode. On POSIX the file is chmodded. Under `core.fileMode=false` (the Windows default) the mode is staged with `git add --chmod=±x` for the call's own destinations only, never with `-f`; this stages the content as well. A gitignored destination exposed by `.mcp-file-access` is written but not staged (`staged: false`, with a warning). On Windows with `core.fileMode=true` the bit can't be set: a tracked mode-only change is refused, and a write that would change the mode gets a warning.
- **`dry_run`**: writes nothing and takes no locks. Outcomes become `would_create`, `would_overwrite` and `would_set_mode`; each differing file gets a unified diff (capped across the call; `binary, differs` for binary files), and a read-only destination keeps its outcome with the reason `read-only — a real copy would be refused`. Every item `identical` means the workspace copies have not drifted from the reference: use it as a drift check.
- **`ref`**: a branch, tag or commit SHA in the reference clone; `main` also finds `origin/main`. An unknown ref triggers one forced fetch (none when auto-fetch is off), then is an error. `ref` on a folder that is not a git repository is an error.
- **Raw bytes**: a reference read as a local folder (not a git repository, or no usable origin default branch), or a non-git workspace, is copied as raw bytes, compared byte for byte, with nothing staged.
- **Result**: a dict with `ref`, `commit` (full SHA; `null` for a folder read), `notes` and `items` in input order. Each item has `source`, `destination`, `outcome`, `reason`, `blob`, `mode`, `staged`, `warnings`, `notes`, and `diff` in a dry run.
- **Outcomes**: `created`, `overwritten`, `mode_set`, `identical`, `refused`, `failed`; a dry run reports `would_create`, `would_overwrite` and `would_set_mode` instead of the first three.

## Known Limitations

- After an upstream default-branch rename, reads follow the old branch until `git remote set-head origin --auto` is run in the reference project.
- With `core.autocrlf=true`, content has LF line endings where the working tree has CRLF.
- Git LFS files show their pointer text, not the file content.
- In a partial clone, reading a file downloads its missing blobs.

## Auto-Rename Behavior

If you specify duplicate reference project names, they are automatically renamed with numeric suffixes:

```bash
# This configuration:
mcp-workspace --project-dir ./project \
  --reference-project name=docs,path=./docs1 \
  --reference-project name=docs,path=./docs2 \
  --reference-project name=docs,path=./docs3

# Results in these reference project names:
# - docs (points to ./docs1)
# - docs_2 (points to ./docs2)  
# - docs_3 (points to ./docs3)
```

## Startup Validation

The server validates reference projects at startup:

- **Valid references**: Added successfully and available to the LLM
- **Invalid references**: Logged as warnings, but server continues with valid ones
- **Path resolution**: Relative paths are resolved relative to the current working directory

## Use Cases

- **Documentation browsing**: Give the LLM access to project documentation or wikis
- **Code examples**: Reference example projects or templates
- **Shared libraries**: Browse common utility libraries or frameworks
- **Configuration files**: Access system or application configuration directories
- **Multi-project development**: Work on one project while referencing related projects

## Security Notes

- Reference project *files* are **strictly read-only** - no write, edit, or delete file operations are possible; `copy_reference_files` writes only workspace destinations, under the workspace's access rules
- All paths are validated to prevent directory traversal attacks: a `..` segment or a `.git` entry under any spelling is refused
- At `origin/<default>`, paths are checked lexically against the tree at that ref and only tracked content is returned — what `git show` already exposes
- When the local folder is read (not a git repository, or no usable origin default branch), the rejections described in [Path Confinement](file-access.md#path-confinement) and the reference project's own gitignore rules and `.mcp-file-access` apply
- The reference tools run `git fetch origin` over the network, at most once per fetch interval per reference project
