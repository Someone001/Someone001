# Automated Project Discovery

The `DISCOVERED INDEX` block inside `README.md` (between `<!-- AUTO-PROJECTS:START -->` and `<!-- AUTO-PROJECTS:END -->`) is updated daily by `.github/workflows/discover-projects.yml`.

## Make a New Project Appear Automatically

1. Create a **public** (non-fork, non-archived) repository under `Someone001`.
2. Add a concise **repository description** (or a clean first sentence in its `README.md`).
3. Add relevant **GitHub topics** (e.g. `cybersecurity`, `fastapi`, `react`, `privacy`) so the classifier assigns the right dossier category.
4. Wait for the daily `03:00 UTC` run, or trigger **Actions → Discover Public Projects → Run workflow**.

## Configure Behavior

Edit `config/projects.json`:
- `featured_exclude`: Flagship repos curated manually (never duplicated in the auto section).
- `exclude_repos`: Repos to always ignore (e.g. `Someone001`, experiments).
- `pinned`: Repos shown first in the order listed.
- `include_forks` / `include_archived`: Set to `true` to include forks or archived repos.
- `min_size_kb`: Skip empty/trivial repos below this size.
- `max_auto_projects`: Maximum rows displayed in the auto-generated table.
- `category_rules`: Map display labels to topic/name keywords.

## Local Dry-Run

```powershell
python scripts/discover_projects.py --dry-run
```
