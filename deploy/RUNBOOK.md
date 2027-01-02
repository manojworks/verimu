# Catalog server runbook (plan-m1 WP10, slice 7)

How to set up the catalog server and run M1 on the real sources. Each step says how to check it.
Stop at a failed check, and do not go on to the next step.

Assumed: a Linux server on the LAN with systemd (design D-2). Replace `<lan-address>` with the
server's LAN address.

## 1. Server setup (once)

1. **PostgreSQL 19, with client tools of the same version** (design D-2, 2026-12-20). An older
   `pg_dump` refuses a newer server, and a newer `pg_restore` cannot restore into an older one.
   - Check: `psql --version` and `pg_restore --version` both say 19.
2. **Roles and database**, as the postgres superuser:
   ```
   sudo -u postgres psql -v owner_password=... -v app_password=... -f deploy/sql/roles.sql
   sudo -u postgres createdb -O verimu_owner verimu_catalog
   ```
   Choose the two passwords now. They go only in `/etc/verimu/verimu.env` (rule 11).
3. **Service user and code.** `verimu` has its home in `/var/lib/verimu` (uv's Python and cache
   go there), and the code in `/opt/verimu`. The admin account may act as `verimu` without a
   password, but not as root, so routine pipeline commands need no `sudo` password:
   ```
   sudo apt-get update && sudo apt-get install -y git curl
   curl -LsSf https://astral.sh/uv/install.sh | sudo env UV_INSTALL_DIR=/usr/local/bin UV_NO_MODIFY_PATH=1 sh
   sudo useradd --system --create-home --home-dir /var/lib/verimu --shell /usr/sbin/nologin verimu
   sudo git clone https://github.com/manojworks/verimu /opt/verimu && sudo chown -R verimu:verimu /opt/verimu
   echo "$USER ALL=(verimu) NOPASSWD: ALL" | sudo tee /etc/sudoers.d/verimu-admin
   sudo chmod 440 /etc/sudoers.d/verimu-admin && sudo visudo -c
   sudo -u verimu bash -c 'cd /opt/verimu && uv sync --frozen'
   ```
   - Check: `sudo -n -u verimu /opt/verimu/.venv/bin/verimu catalog --help` prints the commands.
4. **Environment file** `/etc/verimu/verimu.env`, mode 600, owner `verimu`. Start from
   `.env.example`. It must set:
   - `VERIMU_CATALOG_DB_URL` (verimu_app) and `VERIMU_CATALOG_OWNER_DB_URL` (verimu_owner);
   - `VERIMU_SOURCE_DB_URL`: the source database's **read-only** account (rule 2);
   - `VERIMU_LYRICS_ROMAN_DIR` and `VERIMU_LYRICS_DEVANAGARI_DIR`, mounted read-only;
   - `VERIMU_SESSION_SECRET`: `python3 -c "import secrets; print(secrets.token_urlsafe(32))"`;
   - `VERIMU_SERVE_HOST=<lan-address>` and `VERIMU_SERVE_PORT=8765`;
   - `VERIMU_YOUTUBE_API_KEY`, if view counts are refreshed or searched from the server.
5. **Migrations.** Run catalog commands through `deploy/scripts/vc`, which runs them as
   `verimu` with the environment file loaded inside the shell, so no secret appears on a
   command line:
   ```
   alias vc=/opt/verimu/deploy/scripts/vc
   vc db upgrade
   ```
   - Check: `vc params show` prints parameter set 3 (P-08 views and lists, P-11 = 10000,
     P-15 = 0.9).
6. **Curator accounts**, the same names as on the trial (the import needs them):
   `vc curator add <name>` for each; `vc curator list` to check.
7. **Curator app service:**
   ```
   sudo cp deploy/systemd/verimu-curator.service /etc/systemd/system/
   sudo systemctl daemon-reload && sudo systemctl enable --now verimu-curator
   ```
   - Check: `curl -s -o /dev/null -w '%{http_code}' http://<lan-address>:8765/login` prints 200.
8. **Backups:** `/etc/verimu/backup.env` (mode 600) holds:
   ```
   VERIMU_BACKUP_DIR=/var/backups/verimu
   VERIMU_BACKUP_OFFSITE=/mnt/bluesea/verimu
   VERIMU_BACKUP_OFFSITE_MOUNT=/mnt/bluesea
   VERIMU_BACKUP_OFFSITE_DAY=daily
   ```
   The second copy goes every night to the external disk, which is mounted by UUID with
   `nofail` (design §16, 2026-12-20). If the disk is not mounted, the backup keeps the local dump
   and fails, and `systemctl status verimu-backup` shows it. Then:
   ```
   sudo cp deploy/systemd/verimu-backup.{service,timer} /etc/systemd/system/
   sudo systemctl daemon-reload && sudo systemctl enable --now verimu-backup.timer
   sudo systemctl start verimu-backup
   cd / && sudo -u postgres env $(sudo grep -v '^#' /etc/verimu/backup.env | xargs) /opt/verimu/deploy/scripts/restore-check.sh
   ```
   - Check: the restore check ends with `passed` (M1 "Done when" point 5). Repeat it monthly.

## 2. First ingest, freeze and seed

| Step | Command | Check |
|---|---|---|
| Survey the source | `vc survey pg` | the mapping lists the song table; review `config/source_mapping.yaml` |
| Ingest the source | `vc ingest pg` | records = number of source songs (about 70,000) |
| Ingest the lyrics | `vc ingest lyrics roman` and `vc ingest lyrics devanagari` | record counts are near the source's lyric counts; **not 0** (the trial had 0) |
| Freeze | `vc snapshot freeze` | `vc snapshot frozen` lists the three snapshots. **Never repeated** (FR-60) |
| Seed | `vc seed` | one recording per source song; the report lists flagged values |

## 3. Cutover from the trial

Do these in one sitting, so no check is made on the trial after its export.

1. On the Mac: stop the trial curator app, then
   `verimu catalog export trial --out ~/verimu-backups/trial-export-<date>.json.gz`.
   Note the counts it prints.
2. Copy the file to the server (`scp`), then `vc import trial <file>`.
   - Refused for a missing curator: add the account (step 1.6) and import again.
   - Refused for songs not in this catalog: the trial copy of the source differs. Check the
     listed songs, then import with `--skip-unmatched`, which leaves them out and lists them.
   - Check: the snapshot record counts, checks and seconds match the export's figures.
     Importing the same file again imports nothing.
3. `vc views checks --count <n>` recreates the open upload checks. `--count` is the number of
   *new* checks, not a total: give the trial's open count (the export's checks minus the done
   ones). Songs already checked are skipped.
4. Tell the curators the new address: `http://<lan-address>:8765`.
5. Keep the trial container and its daily backup until step 2's counts match. Then, with the
   product owner's agreement: `docker rm -f -v verimu-trial`.

## 4. Popularity, focus set and baseline (slice 6)

**List collections** live in `/var/lib/verimu/lists/<list>/<time>/` and never in the repository
(product owner, 2026-12-22). Once, as `verimu` (no sudo: `verimu` owns `/var/lib/verimu`),
create the folder and let the backup user (`postgres`) read it, so the nightly second copy
includes it (`backup.sh`, `VERIMU_BACKUP_FILES`):
```
sudo -n -u verimu bash -c 'mkdir -p -m 750 /var/lib/verimu/lists && setfacl -m u:postgres:x /var/lib/verimu && setfacl -R -m u:postgres:rX /var/lib/verimu/lists && setfacl -R -d -m u:postgres:rX /var/lib/verimu/lists'
```
- Check: `sudo -n -u verimu getfacl -p /var/lib/verimu/lists` shows `user:postgres:r-x` and
  `default:user:postgres:r-x`, and the next backup log (`journalctl -u verimu-backup`) says
  `files: /var/lib/verimu/lists copied`. (The admin user may switch to `verimu` without a
  password, but not to `postgres`, so `sudo -n -u postgres` does not work here.)

| Step | Command | Check |
|---|---|---|
| Collect a list | `vc lists collect <list> --out /var/lib/verimu/lists` | entries, rows left out, with film and year; a new dated folder |
| Ingest the lists | `vc ingest lists <file>` (a collection's `list.csv`, or a file made from `config/popularity_list_template.csv`) | per list: entries and bad rows; fix bad rows in the file and re-ingest |
| Match, measured first | `vc lists match --dry-run` | writes nothing: what would be stored, a sample of 50 new matches and the 20 lowest-scored; the product owner agrees before the real run (slice 11a) |
| Match | `vc lists match` | per list: matched, ambiguous, weak, unmatched |
| Trial cut | `vc segment --trial --out reports/popularity-trial` | the product owner reviews the totals (design §14.1) and approves, with the date |
| Segments | `vc segment` | popular and long-tail per decade; a rerun writes nothing |
| Focus set | `vc focus draw --seed <n> --approval "product owner, <date>"` | members, popular, drawn; stops if popular originals exceed P-11 |
| Baseline | `vc baseline draw --seed <n>` | 200 popular and 200 long-tail; 400 band-3 items in the queue |

**Upload search** (D-1 §6): 95 songs of the sample a day, within the free YouTube quota
(product owner, 2026-12-29: daily, by timer). Once the sample is searched it does nothing.

| Step | Command | Check |
|---|---|---|
| Daily timer (once, sudo) | `sudo cp /opt/verimu/deploy/systemd/verimu-views-search.{service,timer} /etc/systemd/system/ && sudo systemctl daemon-reload && sudo systemctl enable --now verimu-views-search.timer` | `systemctl list-timers verimu-views-search.timer` shows the next run at 04:00 |
| By hand | `vc views search --limit 95` | searched, quota units, left in the sample; at most once a day |

Logs: `journalctl -u verimu-views-search` (each run prints the songs left).

Write each seed into the plan's status table. The draws are never repeated; when a list is
added later: `vc ingest lists`, `vc lists match`, `vc segment`, then
`vc focus grow --reason "<list> added"`.

## 5. Category list (slice 14)
The category list is `config/categories.yaml` (design §6.1). After a pull that changes it:

| Step | Command | Check |
|---|---|---|
| Rename | `vc categories` | values renamed, curator values kept, tags not on the list; a rerun says the categories already match |
| Restart | `sudo systemctl restart verimu-curator` | the baseline screen shows the new list as tick boxes |

## 6. Published songs for the music player (slice P1)
The `published` schema holds the reviewed songs (`intent/music-player/plan.md` §5).

| Step | Command | Check |
|---|---|---|
| Migrate | `vc db upgrade` | migration 0011 applied |
| Publish | `vc publish` | songs published, added, changed, removed; names matched by name (check them) and not linked |
| Rerun | `vc publish` | "Nothing changed" |
| Nightly timer | `sudo cp /opt/verimu/deploy/systemd/verimu-publish.{service,timer} /etc/systemd/system/ && sudo systemctl daemon-reload && sudo systemctl enable --now verimu-publish.timer` | `systemctl list-timers verimu-publish.timer` shows the next run at 02:00 |

**Song grader (slice 9, design §13).** After `vc db upgrade` (migration 0014):

| Step | Command | Check |
|---|---|---|
| First grading | `vc grade` | every record graded (about 70,000 grade rows the first time); a rerun adds 0 rows |
| Nightly (once, sudo) | `sudo cp /opt/verimu/deploy/systemd/verimu-publish.service /etc/systemd/system/ && sudo systemctl daemon-reload` | the unit now runs grade, publish, names queue |
| Curator app (sudo) | `sudo systemctl restart verimu-curator` | the home page shows *Grades*; a song page shows its grade |

Run `vc grade` by hand after a stage that changes values (seed, categories, focus grow).

**Person checks (slice 10a, design §13).** After `vc db upgrade` (migration 0015):

| Step | Command | Check |
|---|---|---|
| Queue | `vc people queue` | person checks created, with the number on songs that wait only for people; a rerun creates 0 and closes 0 |
| Nightly (once, sudo) | `sudo cp /opt/verimu/deploy/systemd/verimu-publish.service /etc/systemd/system/ && sudo systemctl daemon-reload` | the unit now runs baseline apply, grade, publish, names queue, people queue |
| Curator app (sudo) | `sudo systemctl restart verimu-curator` | the home page lists *Person checks* (band 2) with a Start button; the first ones are people on songs that wait only for people |

A confirmed person counts on every song that credits them; those songs are regraded at once.
A person the curator could not tell is not asked again by the nightly queue; the person page's
*Check this person* opens a new check.

**Pick next (design §11.1, product owner 2027-01-02).** No migration. After the pull:

| Step | Command | Check |
|---|---|---|
| Curator app (sudo) | `sudo systemctl restart verimu-curator` | the home page shows *Pick next (p)* above the bands, with this week's time and open items for baseline records and person checks |

Pick next alternates baseline records and person checks, the one with less curator time this
week first, so each gets half (P-14).

**Song reviews (slice 10b, design §11.2).** No migration. After the pull:

| Step | Command | Check |
|---|---|---|
| Queue | `vc songs queue` | song reviews created, popular and long-tail; songs waiting for their baseline record and songs left out (only unknowns) counted; a rerun creates 0 and closes 0 |
| Nightly (once, sudo) | `sudo cp /opt/verimu/deploy/systemd/verimu-publish.service /etc/systemd/system/ && sudo systemctl daemon-reload` | the unit now runs baseline apply, grade, publish, names queue, people queue, songs queue |
| Curator app (sudo) | `sudo systemctl restart verimu-curator` | the home page lists *Song review* (band 1: Songs) with a Start button; a song page with an open review shows *Review this song* |

The general *Next item* now starts with song review (band 1). Use the Start buttons to work on
people or the baseline.

**Baseline answers applied (slice 16, spec FR-60, design §11.2).** No migration. After the pull:

| Step | Command | Check |
|---|---|---|
| First apply | `vc baseline apply` | answers applied by attribute, with verified and unknown counts; the rest listed as not applied (names waiting for a name link, and so on); the songs touched are regraded |
| Rerun | `vc baseline apply` | 0 applied, and no run recorded |
| Publish | `vc publish` | "Nothing changed": the player already shows the labels |
| Nightly (once, sudo) | `sudo cp /opt/verimu/deploy/systemd/verimu-publish.service /etc/systemd/system/ && sudo systemctl daemon-reload` | the unit now runs baseline apply, grade, publish, names queue (and, from slice 10a, people queue) |
| Curator app (sudo) | `sudo systemctl restart verimu-curator` | a baseline song's page shows its answers as *verified*, with the curator's citation |

An answer is applied once. An attribute with a name still waiting for a link is applied on the
first night after the link is decided. An attribute that already has a curator decision is
never overwritten; the command lists it.

**Name links (slice 15, design §11.7).** After `vc db upgrade` (migration 0013):

| Step | Command | Check |
|---|---|---|
| Queue | `vc names queue` | items created for the names matched by name or not linked; a rerun creates 0 |
| Nightly (once, sudo) | `sudo cp /opt/verimu/deploy/systemd/verimu-publish.service /etc/systemd/system/ && sudo systemctl daemon-reload` | the unit now runs the publish, then the queue |
| Curator app (sudo) | `sudo systemctl restart verimu-curator` | the home page lists *Name links* with a Start button |
| Reviewer account | `vc curator add <name>` (asks for a password) | they can log in at http://10.0.0.179:8765 |

Logs: `journalctl -u verimu-publish`. To stop writing the change log (production), set
`VERIMU_PUBLISH_CHANGE_LOG=false` in `/etc/verimu/verimu.env`.

## 7. Music player API (slice P2)
The player reads the published schema only, as `verimu_reader` (`intent/music-player/plan.md`
§3, §6). Steps with `sudo` are the product owner's.

| Step | Command | Check |
|---|---|---|
| Reader role (once, sudo) | `sudo -u postgres psql -v reader_password=... -f /opt/verimu/deploy/sql/reader_role.sql` | `CREATE ROLE` |
| Environment (sudo) | add to `/etc/verimu/verimu.env`: `VERIMU_PLAYER_DB_URL=postgresql+psycopg://verimu_reader:...@localhost:5432/verimu_catalog`, `VERIMU_PLAYER_HOST=<lan-address>`, `VERIMU_PLAYER_PORT=8770`, `VERIMU_PLAYER_INTERNAL=true` (testing only; leave it out in production) | |
| Pull and migrate | `vc db upgrade` | migration 0012 applied; it stops with a message if the reader role is missing |
| Publish | `vc publish` | every song changed once (new search keys and source values), summary written |
| Service (sudo) | `sudo cp /opt/verimu/deploy/systemd/verimu-player.service /etc/systemd/system/ && sudo systemctl daemon-reload && sudo systemctl enable --now verimu-player` | `curl -s http://<lan-address>:8770/api/config` prints `{"internal_available":true}` |

Web pages (slice P3): `http://<lan-address>:8770/`. They are built on the Mac and committed, so the
server needs no Node. After a pull that changes the player (its code or `src/verimu/player/web/`):
`sudo systemctl restart verimu-player`, then open the page and check the player bar at the bottom says
*Playback coming soon*.

The API's own documentation: `http://<lan-address>:8770/api/docs`. Logs: `journalctl -u
verimu-player`. Choose the reader password now; it goes only in the environment file (rule 11).
