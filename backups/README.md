# Eduvia backups (R33)

## How it works
`python manage.py backup_site` runs nightly from cron. It:
1. creates a `BackupRun` row (status `running`);
2. runs `pg_dump` (plain SQL, gzip level 6, `--no-owner`) using the connection
   settings of `DATABASES['default']`; the password goes in `PGPASSWORD`, never on the command line;
3. tars and gzips `MEDIA_ROOT` (skipped with `--skip-media` / `--database-only`;
   a missing `MEDIA_ROOT` is recorded as a warning, not a failure);
4. writes both files to `<output-dir>/YYYYmmdd-HHMMSS/` (folder mode 0700):
   `eduvia-YYYYmmdd-HHMMSS.sql.gz` and `media-YYYYmmdd-HHMMSS.tar.gz`;
5. marks the row `success` with paths and sizes, then deletes folders beyond `--keep`
   (default 7). Only folders named `YYYYmmdd-HHMMSS` are considered and the folder
   just written is never deleted.

Output dir: `--output-dir`, else `settings.BACKUP_DIR` if you define it, else `/var/backups/eduvia`.
The command only reads the database and `MEDIA_ROOT`; it never modifies them.

## Alerts
- If any step fails, the row becomes `failed` with the error text, every staff user
  (`is_staff=True`) gets an in-app notification in Arabic naming the failing step, and the
  command exits non-zero so cron mails MAILTO.
- `python manage.py check_backup` (09:00) exits non-zero and notifies staff when there is
  no successful run finished within 36 hours. This also catches a backup that never started.
- History is visible read-only in the Django admin under "Backup runs".

## Restore
Stop gunicorn first if restoring over a live site. Use the stamp of the set you want.

    # database: into a fresh, empty database
    createdb eduvia_restore
    gunzip -c /var/backups/eduvia/STAMP/eduvia-STAMP.sql.gz | psql -v ON_ERROR_STOP=1 --dbname eduvia_restore


    # media: into the (empty) media directory
    mkdir -p /data/media
    tar -xzf /var/backups/eduvia/STAMP/media-STAMP.tar.gz -C /data/media

Verify: `psql --dbname eduvia_restore -c "SELECT count(*) FROM django_migrations;"` returns
rows, and a few files under `/data/media` open correctly. Point `DB_NAME` at the restored
database to run the site against it.

## One-time setup on the server
1. Add `'backups'` to `INSTALLED_APPS`, then `python manage.py makemigrations backups && python manage.py migrate`.
2. Install the PostgreSQL client tools (`pg_dump`, version >= the server's) and make sure `tar` and `gzip` exist.
3. `sudo mkdir -p /var/backups/eduvia && sudo chown eduvia: /var/backups/eduvia && sudo chmod 700 /var/backups/eduvia`.
4. Copy `backups/cron.example` to `/etc/cron.d/eduvia-backup` and edit user, paths and MAILTO.
   The cron user must be able to read the same environment values (`.env` in the project
   directory, or exported variables) that gunicorn uses.
5. Run `python manage.py backup_site` once by hand, confirm the folder and the "Backup runs" entry.
6. Do a real restore test (section above) into a scratch database.
7. Copy `/var/backups/eduvia` off the server (rsync/object storage); backups on the same disk do not survive disk loss.
