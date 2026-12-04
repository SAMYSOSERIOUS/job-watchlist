# Job watchlist

Reads the public job lists of the companies in `companies.csv` every morning,
keeps data/AI jobs in Germany that a graduate can apply for, and scores them.

- `results/latest.md` : today's jobs, new ones first, best matches next
- `results/health.md` : which companies could be read and which could not
- `companies.csv` : the watchlist (name, city, hiring system, id). Leave the
  system empty and the script works it out by itself.

Run by hand: `python watch.py` (Python 3.10+, no installs needed).
Tests: `python tests/test_watch.py`.
