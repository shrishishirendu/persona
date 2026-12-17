# Persona recruitment AI: requirements

Dec 17, 2026 · @Shishir

## Overview

Persona (branded “Talent iSOFT” in emails and PDFs) is an AI recruitment platform for an agency’s recruiters. It takes a job description and a pool of CVs through one pipeline: parse, match, review, AI video interview, profile uplift, then client delivery. Every step except client delivery is built end to end; delivery is a “Coming soon” placeholder.

**Stack:** Next.js 14 (App Router, TypeScript, Tailwind) frontend and a FastAPI (Python) backend, deployed together on Vercel with the backend behind `/api/backend`. MongoDB Atlas stores all records; vectors live in MongoDB Atlas Vector Search or Weaviate Cloud (switchable). OpenAI supplies parsing, embeddings, reasoning, text-to-speech and transcription. Recordings and files go to Vercel Blob in production and local disk in development.

**Pipeline statuses:** Uploaded → Matched → Approved → Shortlisted → Interview Sent → Interview Completed → Uplifted → Sent.

### What is built today

| Module | Screen | Build status | What it does now |
| --- | --- | --- | --- |
| Recruiter sign-in | /sign-in, /forgot-password, /reset-password | Complete | Email and password login, session cookie, remember me, password reset by email, rate limiting |
| Dashboard | / | Complete | Counts of jobs, candidates and matches, with recent activity |
| Job upload | /upload-job | Complete | Upload a JD file (PDF, DOCX, TXT); GPT splits it into one or more roles and extracts skills, experience and domain; adds client, location, salary |
| CV upload | /upload-cvs | Complete | Upload CVs; GPT extracts contact details, skills, experience, education, work rights, notice period; original file kept |
| Matching | /matches/\[jobId\] | Complete | Embeds every job and CV and scores each candidate against each job by vector similarity; ranked list per job |
| Match analysis | Candidate detail | Complete | Skill-by-skill analysis (exact, alias, embedding, CV evidence) plus a GPT-4o fit report: strengths, risks, missing skills, suggested questions |
| Top candidates | /top-candidates | Basic | Shows the single best match per job; no filtering or actions |
| Candidate review | /candidate-review | Complete | Move candidates through Approved and Shortlisted, record disposition and notes, schedule interviews, view interview results |
| AI video interview | /interview/\[token\] (candidate-facing) | Complete | Emailed link (7-day expiry); 5 tailored questions read aloud by TTS; 30-second video answers recorded in browser; Whisper transcription |
| Interview assessment | Candidate review | Complete | GPT-4o scores each answer, checks answers against CV claims, and adds video observations (head orientation, face presence, speaker count) |
| Profile uplifting | /uplift | Complete | Builds an editable client profile from verified CV data; recruiter must confirm accuracy before a branded PDF is generated |
| Client delivery | /delivery | Not built | Placeholder page only; no sending, tracking or client portal |
| Client management | None | Not built | A `clients` collection exists but nothing reads or writes it |

## User roles

The system has one signed-in role today (recruiter) and one anonymous role (candidate). Client and admin roles are implied by the product but not built.

| Role | Access | Built? |
| --- | --- | --- |
| Recruiter | Signs in; uploads jobs and CVs; reviews matches; schedules interviews; reviews results; edits and generates uplifted profiles | Yes |
| Candidate | No account. Opens a single-use emailed link, records video answers, sees a completion screen | Yes |
| Administrator | Creates recruiter accounts. Today this is a command-line script (`create_recruiter.py`), not a screen | Script only |
| Client (hiring company) | Would receive uplifted profiles and give feedback | No |

## Functional requirements

Requirements below describe the product as built, plus the missing pieces needed to finish the pipeline. Items tagged **\[Gap\]** are not built yet; everything else exists in the code.

### FR-1 Authentication and accounts

1. FR-1.1 Recruiters sign in with email and password; passwords are hashed with Argon2 and need 12+ characters with upper case, lower case and a digit.
2. FR-1.2 A session lasts 8 hours, or 30 days with “remember me”, held in an HTTP-only cookie.
3. FR-1.3 Sign-in is limited to 8 attempts per IP and email per 15 minutes.
4. FR-1.4 Recruiters reset a forgotten password through an emailed link valid for 30 minutes; resetting signs out all other sessions.
5. FR-1.5 All recruiter pages and APIs require a valid recruiter session.
6. FR-1.6 **\[Gap\]** An administrator can create, deactivate and manage recruiter accounts from the app.

### FR-2 Job intake

1. FR-2.1 A recruiter uploads a job description as PDF, DOCX or TXT, with optional client name, location, salary range and experience.
2. FR-2.2 The system detects one or several roles in a file and ignores recruiter admin notes.
3. FR-2.3 For each role it extracts title, required skills, nice-to-have skills, minimum years, domain and a one-line summary.
4. FR-2.4 Each new job is embedded and matched against every existing candidate straight away.
5. FR-2.5 **\[Gap\]** A recruiter can edit, close or archive a job and link it to a client record.

### FR-3 Candidate intake

1. FR-3.1 A recruiter uploads one or more CVs as PDF, DOCX or TXT.
2. FR-3.2 The system extracts name, email, phone, skills, years of experience, domains, work rights, notice period, work history, projects, certifications, education and key achievements.
3. FR-3.3 The original CV file is stored and downloadable.
4. FR-3.4 Each new candidate is embedded and matched against every existing job.
5. FR-3.5 **\[Gap\]** Duplicate candidates (same person, new CV) are detected and merged.
6. FR-3.6 **\[Gap\]** A recruiter can correct parsed fields on the candidate record.

### FR-4 Matching and analysis

1. FR-4.1 Each job and candidate pair gets one match record with a similarity score; duplicates are prevented.
2. FR-4.2 A recruiter sees candidates ranked by score for each job, and jobs ranked for each candidate.
3. FR-4.3 Skill analysis classifies each required skill as matched, experience-backed, transferable or gap, with the evidence from the CV.
4. FR-4.4 On request, GPT-4o writes a fit report: summary, strengths, risks, technical, experience and education match percentages, matched and missing skills, and suggested interview questions. The report is cached on the match.
5. FR-4.5 A recruiter can re-run matching for a job.
6. FR-4.6 The Top Candidates page shows the best match for each job.

### FR-5 Candidate review and pipeline

1. FR-5.1 A recruiter moves a match through Matched, Approved and Shortlisted, with a note on each change.
2. FR-5.2 A recruiter records the candidate’s disposition: Willing, Not Willing, or No Show.
3. FR-5.3 Scheduling an interview needs a candidate email; it moves the match to Interview Sent.
4. FR-5.4 A recruiter can open the interview results, watch each answer video and read transcripts and scores.
5. FR-5.5 A recruiter can retry a failed or stuck interview assessment.

### FR-6 AI video interview

1. FR-6.1 Scheduling generates 5 open questions from the job description and the candidate’s CV, mixing technical and behavioural.
2. FR-6.2 The candidate gets an email with a unique link that expires after 7 days.
3. FR-6.3 The interview page checks camera and microphone, reads each question aloud, and records up to 30 seconds of video per answer.
4. FR-6.4 Each answer is uploaded (direct to Blob storage in production, max 100 MB) and transcribed with Whisper.
5. FR-6.5 When all answers are in, the match moves to Interview Completed.
6. FR-6.6 **\[Gap\]** The candidate can choose a time, retake a question, or request accessibility adjustments.

### FR-7 Interview assessment

1. FR-7.1 GPT-4o scores each answer from 0 to 100 and gives an overall score, a summary, key observations and areas to probe. It does not make a hiring decision.
2. FR-7.2 A CV consistency check lists claims the answers supported and any genuine inconsistencies, with a 0 to 100 score.
3. FR-7.3 Video observations report face presence, sustained downward gaze, rapid head movement and the number of speakers, using MediaPipe and pyannote. They do not change any score.
4. FR-7.4 Video observation text is filtered so it never uses banned terms (for example emotion or personality labels).
5. FR-7.5 The assessment runs in resumable stages so a long video job survives serverless time limits.

### FR-8 Profile uplifting

1. FR-8.1 After approval, the system creates a client profile from the verified CV data only: title, summary, core and technical skills, experience, achievements, education, certifications, contact and work rights.
2. FR-8.2 A recruiter edits any field and hides any section.
3. FR-8.3 A recruiter must confirm factual accuracy before the final CV can be generated.
4. FR-8.4 The system generates a branded PDF and lets the recruiter download it and the original CV.
5. FR-8.5 The profile shows the match score, interview score and a combined score.
6. FR-8.6 **\[Gap\]** GPT rewrites the summary and achievements for the target role, while keeping to verified facts. Today the profile is a structured copy of the CV with no AI rewriting.

### FR-9 Client delivery \[Gap\]

1. FR-9.1 A recruiter selects one or more generated profiles for a job and sends them to the client contact by email or a secure link.
2. FR-9.2 The system records what was sent, to whom and when, and moves the match to Sent.
3. FR-9.3 The client can view profiles, and approve, reject or request an interview.
4. FR-9.4 Client feedback is visible to the recruiter on the match.

### FR-10 Clients and reporting \[Gap\]

1. FR-10.1 A recruiter manages client companies and their contacts, and links jobs to them.
2. FR-10.2 A dashboard shows funnel counts per job and per client, time in each stage, and interview completion rates.

## Non-functional requirements

### Security and privacy

1. NFR-1 Session tokens are signed JWTs in HTTP-only, SameSite=Lax cookies, Secure in production; the app refuses to start in production without `AUTH_SECRET`.
2. NFR-2 Interview links use a 48-byte random token and expire after 7 days.
3. NFR-3 Uploaded files are checked by extension and size, and stored under safe, server-generated paths.
4. NFR-4 API keys (OpenAI, Hugging Face, Weaviate, SMTP, Blob) live only in backend environment variables and are never logged or sent to the browser.
5. NFR-5 **\[Gap\]** Candidate consent to recording and AI assessment is captured and stored before the interview starts.
6. NFR-6 **\[Gap\]** Retention and deletion rules exist for CVs, videos and transcripts, including a candidate’s request to delete their data (Australian Privacy Principles).
7. NFR-7 **\[Gap\]** Recruiter actions (status changes, profile edits, sends) are recorded in an audit log.

### Responsible AI

1. NFR-8 AI outputs present facts and scores; they never state a hiring decision.
2. NFR-9 Video observations are separate from scores and cannot use emotion, personality, honesty or protected-attribute language.
3. NFR-10 No voiceprint or face embedding is stored.
4. NFR-11 Uplifted profiles contain only CV-verified information, and a recruiter must confirm accuracy before generation.
5. NFR-12 **\[Gap\]** Thresholds for video observations are tuned on consented recordings, and scoring is checked for bias across candidate groups.

### Performance and reliability

1. NFR-13 Video assessment runs in checkpointed stages so each request stays within serverless time limits and can be retried.
2. NFR-14 Missing optional models (MediaPipe, pyannote) give a clear “unavailable” result instead of failing the interview.
3. NFR-15 **\[Gap\]** Matching is all-to-all on every upload, so cost and time grow with jobs × candidates; a limit or background queue is needed before large volumes.
4. NFR-16 **\[Gap\]** Login rate limits are held in process memory, so they reset on restart and are not shared across serverless instances.

### Usability and compatibility

1. NFR-17 The candidate interview works in modern desktop and mobile browsers that support MediaRecorder, with clear messages for denied or missing camera and microphone.
2. NFR-18 **\[Gap\]** The interview page meets WCAG 2.1 AA, including captions for spoken questions.

### Maintainability

1. NFR-19 The backend has about 130 automated tests across auth, uploads, storage, vectors, skill aliases, uplifting and video assessment.
2. NFR-20 **\[Gap\]** The frontend has no automated tests, and `main.py` is one 166 KB file that should be split into modules.

## Data model and integrations

MongoDB (database `recruitment_ai`) is the source of truth for every record; the vector store holds only vectors and IDs.

| Collection | Holds | In use? |
| --- | --- | --- |
| jobs | Parsed roles, raw JD text, client, location, salary, embedding | Yes |
| candidates | Parsed CV fields, raw CV text, stored CV file reference, embedding | Yes |
| matches | One record per job and candidate: score, status, note, cached analysis | Yes |
| interviews | Token, questions, answer videos and transcripts, assessment, video observations, progress checkpoints | Yes |
| generated\_profiles | Editable uplift profile, recruiter confirmation, PDF reference, status | Yes |
| recruiter\_users | Recruiter accounts, password hash, session version | Yes |
| password\_reset\_tokens | Hashed one-time reset tokens | Yes |
| clients | Client companies | Declared, unused |
| recruiters | Older recruiter collection | Declared, unused |

| Integration | Used for | Configuration |
| --- | --- | --- |
| OpenAI gpt-4o-mini | Parsing JDs and CVs | `OPENAI_API_KEY` |
| OpenAI gpt-4o | Match reports, interview questions, answer scoring, CV consistency | `OPENAI_API_KEY` |
| OpenAI text-embedding-3-small | Job, candidate and skill embeddings (1,536 dimensions) | `OPENAI_API_KEY` |
| OpenAI tts-1 and whisper-1 | Reading questions aloud; transcribing answers | `OPENAI_API_KEY` |
| MongoDB Atlas (+ Vector Search) | Records and default vector search | `MONGODB_URI`, index `autoembed_index` |
| Weaviate Cloud | Optional vector search | `VECTOR_BACKEND=weaviate`, `WEAVIATE_URL`, `WEAVIATE_API_KEY` |
| Vercel Blob | CVs, interview videos, profile PDFs in production | `BLOB_READ_WRITE_TOKEN` |
| SMTP | Interview invitations, password reset emails | `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `EMAIL_FROM` |
| MediaPipe Face Landmarker | Head orientation and face presence (model bundled) | `FACE_LANDMARKER_MODEL_PATH` |
| pyannote Community-1 (Hugging Face) | Counting speakers in a recording | `HUGGINGFACE_TOKEN` |
| FFmpeg (imageio-ffmpeg) | Decoding recordings | Bundled |

Hosting: one Vercel project serves the Next.js frontend and routes `/api/backend/*` to the FastAPI service. The backend README still mentions Render, which looks out of date.

## Gaps, risks and open questions

The biggest missing piece is client delivery, the last step of the pipeline. A few smaller issues in the current code are worth fixing first.

### Issues found in the code

| Issue | Where | Impact |
| --- | --- | --- |
| Disposition “Not Willing” sets the match status to Sent, the status meant for profiles delivered to a client | Candidate review page | Pipeline counts and reports will be wrong |
| Profile status “Delivered” is defined but nothing sets it | Uplift types | Delivery state cannot be tracked |
| The backend README lists `POST /matches/analyse-top/{job_id}`, but that endpoint does not exist; the frontend loops over single analyses instead | Backend README, api.ts | Slower and costlier batch analysis; misleading docs |
| Anyone holding an interview link can call the assessment and text-to-speech endpoints repeatedly | Public interview endpoints | Unbounded OpenAI cost if a link leaks |
| Matching runs every job against every candidate on each upload | Upload endpoints | Cost and latency grow quickly with volume |
| Root README is one line; backend README still says the API runs on Render | Repository | Onboarding friction |

### Open questions

- [ ] How should profiles reach clients: email attachment, secure link, or a client portal?
- [ ] Should clients have accounts and give feedback in the app?
- [ ] Should profile uplifting use AI to rewrite summaries for the target role, or stay a structured copy of the CV?
- [ ] Is one agency the only tenant, or must several agencies share the platform with separated data?
- [ ] What consent wording and retention period apply to interview recordings?
- [ ] Should recruiters have different permissions (for example admin, team lead, recruiter)?
- [ ] What volume of jobs and CVs per month should the system handle?
- [ ] Are “Persona” and “Talent iSOFT” the same product name, and which should candidates see?
