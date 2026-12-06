# Camerin Batch Hub

Attendance, syllabus, exams (weekly + mock interviews) and the automatic monthly master report for the
whole institute. Django REST + React.

## Who can do what
| | Technical Head / Operational Lead | Faculty |
|---|---|---|
| See batches | all | only their own |
| Create / edit batches, assign faculty + slot, mark Completed | yes | no |
| Split a batch, move a student to another batch | yes | no |
| Create faculty logins, courses, holidays | yes | no |
| Add students to a batch | any batch | own batch |
| Attendance, syllabus, exams, manual monthly statuses | any batch | own batch |
| Create mock templates for others to reuse | yes | yes |

## Rules built in
- Fixed slots: 1 09:00-10:30, 2 10:45-12:15, 3 12:15-13:45, 4 14:15-15:45, 5 16:00-17:30.
  A faculty can have only one active batch per slot (the database enforces it). Completing a batch frees the slot.
- Classes run every day except holidays (Admin > Holidays). Attendance cannot be saved on a holiday or a future date.
- Late counts as present. Monthly status: attendance % > 60 -> Completed, otherwise Att. Short (exactly 60% = Att. Short;
  flip `ATT_THRESHOLD_INCLUSIVE` in `core/services.py`). Manual statuses (Transfer, Drop, Paused Course, Not Responded,
  Placed) always win. Overall % = total present / total days.
- **Batch split** (e.g. CAM26-42 -> new CAM26-98 for DSML): the chosen students move to the new batch, the original keeps
  the rest. Moved students keep their attendance and marks history (it counts in their overall %). The new batch gets its own
  syllabus copy (sessions the parent already finished are marked done) and runs independently.
- **Transfer** to another batch: fresh start. Old attendance stays on file (Students > History) but does not carry over.
- New batch: the course's master syllabus is copied in and the end date = start + course duration.
- Weekly exam: faculty chooses the max marks. Mock interview: criteria grouped as Technical / Communication, built by the
  faculty or copied from a saved template ("Suggested - Python mock" is seeded).

## Run locally
```bash
cd backend
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python manage.py migrate
python manage.py seed_defaults                          # courses + suggested mock template
python manage.py createsuperuser                        # acts as Technical Head
python manage.py runserver                              # http://localhost:8000

cd ../frontend
npm install
npm run dev                                             # http://localhost:5173
```
Sign in as the superuser, open **Admin > Faculty** to create logins for the Operational Lead and each faculty.

### Optional: import the existing Google Sheets (download each as .xlsx)
```bash
python manage.py import_sheets /path/to/folder --faculty <username>
```
Files must start with SLOT1 / SLOT2 / SLOT3 / SLOT5 and Master. `--faculty` assigns those four batches to that login
(create it first). Re-importing replaces attendance/syllabus/exams of those four batches, so import once before using the app.

## Deploy later
Render (backend): build `pip install -r requirements.txt && python manage.py collectstatic --no-input && python manage.py migrate`,
start `gunicorn config.wsgi`. Env: `DJANGO_SECRET_KEY`, `DJANGO_DEBUG=0`, `ALLOWED_HOSTS`, `DATABASE_URL` (Postgres - SQLite is
wiped on redeploy), `CORS_ORIGINS`, `CSRF_ORIGINS`. Vercel (frontend): root `frontend`, env `VITE_API_URL=https://<backend>/api`.

## Tests
`python manage.py test core` (21 tests: rules, split/transfer, permissions, slot clashes, exams, import).
