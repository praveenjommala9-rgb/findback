# FindBack — Lost & Found Detective

An AI-assisted campus lost-and-found workflow for PromptWars. Students report lost or found items, receive account-specific matching suggestions, submit private proof of ownership, and recover items after a human custodian verifies the claim and checks a one-time pickup code.

## Architecture

- Frontend: responsive HTML/CSS and JavaScript, Firebase Email/Password Authentication, private dashboard tabs, live counts, lost/found quick actions, image preview, evidence cards and pickup-code display.
- Backend: Python FastAPI, validates Firebase ID tokens and enforces authorization on every private API.
- Database: Cloud Firestore. Reports, JPEG photos (re-encoded, stripped of metadata, bounded to 350 KB), potential matches, claim states and AI review results are stored server-side. No public photo bucket or local SQLite dependency.
- Matching: a bounded scan of the newest 100 reports, comparing description tokens, campus location, full timestamps and image colour/layout signatures. Candidate reasons are visible. Gemini compares up to four consenting candidate photos per request; its assessment is advisory, not proof of ownership.
- Recovery: the lost report owner claims a match; the configured custodian physically checks the private detail, approves and reserves both records; a hashed, randomly generated pickup code and confirmed handover are required to mark both recovered. Firestore transactions prevent double approval.
- Private notifications: dashboard automatically refreshes matching suggestions while signed in (45 seconds). No email/SMS or push delivery is claimed.

## Local setup (Windows PowerShell)

Extract the ZIP to a new folder (do not overwrite the old project). Open PowerShell in that folder.

```powershell
python -m pip install -r requirements-dev.txt
$env:GOOGLE_APPLICATION_CREDENTIALS = "$HOME\Downloads\firebase-key.json.json"
$env:GEMINI_MODEL = "gemini-3.5-flash-lite"
if (-not $env:GEMINI_API_KEY) {
  $key = Read-Host "Gemini API key" -AsSecureString
  $env:GEMINI_API_KEY = [System.Net.NetworkCredential]::new('', $key).Password
}
python -m unittest -v
python app.py
```

Open http://localhost:8080. Create a test account. In Firebase Console > Authentication > Users, copy its UID if this is to be the custodian. Stop the server with Ctrl+C, set `$env:ADMIN_UID = "your UID"`, and restart `python app.py`. The role is never granted by client-side controls.

Keep Firestore production rules closed: the included firestore.rules denies all browser access. Firebase Admin's service account accesses Firestore through the backend. Never place the service account JSON in the project or public GitHub repository. Firebase web config is intentionally public; it is not a service account secret. Keep Gemini credentials server-side.

## Deploy on Vercel

The organizers confirmed Vercel is accepted for this participant. FastAPI uses root app.py; select FastAPI/framework auto-detection and leave the root directory as the repository root. No npm build is needed. Cloud Run can also run the provided Dockerfile if approved billing later becomes available.

Create an empty **public GitHub repository** named findback. Do not initialize it with extra files. From the extracted project folder:

```powershell
git init -b main
git add .
git status
git diff --cached --stat
git commit -m "Build FindBack campus recovery platform"
git remote add origin https://github.com/YOUR_USERNAME/findback.git
git push -u origin main
git branch
```

Review staged files before committing. No service keys, API secrets, test databases, or generated virtual environments belong in GitHub. The submission link is the public repository URL ending in .git.

In Vercel, import the public GitHub repository. Set environment variables privately for Production:
- FIREBASE_SERVICE_ACCOUNT: full contents of the existing JSON file. To copy without printing: `Get-Content -Raw "$HOME\Downloads\firebase-key.json.json" | Set-Clipboard`. Paste only into Vercel's environment-variable value, then clear the clipboard with `Set-Clipboard -Value ""`. Mark sensitive where supported.
- GEMINI_API_KEY: your own working key, entered privately.
- GEMINI_MODEL: gemini-3.5-flash-lite (the working model tested during PromptWars).
- ADMIN_UID: UID of your custodian account, not email or display name.

Deploy. If you add/change environment variables afterward, redeploy. Keep the production URL publicly reachable (disable protection on production if enabled). User accounts protect private data, not the public landing page. Add the deployed hostname under Firebase Authentication > Settings > Authorized domains if required for authentication flows.

## Verification

`python -m unittest -v` exercises server endpoints, mocked Firestore operations and mocked Gemini calls: auth rejection, private data access, invalid photos, timestamps, consent, retry, ownership claim, competing claims and pickup-code handover. It also checks UI markup, the tab-to-panel contract, unique IDs and mandatory photo controls. It does not simulate Firestore concurrent retries and does not substitute for a real browser or cloud test.

Real end-to-end smoke test:
1. Open the app, create one student account and one custodian account; configure ADMIN_UID.
2. In student account report a missing bottle, with photo and approximate campus date/time. Opt in to Gemini.
3. In another browser/account report a similar found bottle at the same location 15 minutes later, using consenting item photos.
4. Student refreshes dashboard, checks match evidence and Gemini review; use retry only if AI review was unavailable.
5. Submit a private ownership detail and save the pickup code.
6. As custodian, open Recovery desk; verify the actual item detail, approve, then enter pickup code and confirm physical handover. Both reports should become Recovered.
7. Refresh/restart, sign in again, verify records persist. Check Firebase Firestore Data tab for reports, photos, matches, claims. Test unauthorized access in a private browser.
8. Verify deployed link publicly opens, repeat the test on deployment before submitting.

Limitations: recent candidate window of 100 reports and up to 12 local candidates, four Gemini images per request; basic colour/layout similarity is not a calibrated confidence score. Gemini may be unavailable due to quota/network; local matching still works, and status reports the failure. No automatic proof of ownership or guaranteed item recovery. Cloud account/credential configuration and live deployment must be verified separately. The supplied source uses actual Firebase APIs; test doubles are confined to test files.

## Submission checklist

- Public single-branch GitHub repository under 10 MB, URL ending .git.
- Public working deployment URL (Vercel exception confirmed by organizers).
- Public LinkedIn post explaining problem, solution, features and actual tools.
- Latest submitted score counts. Submit first attempt only after smoke tests; use second attempt only if fixes are justified.
