# eHealth Chatbot

A medication-safety chatbot for patients and clinicians. A **FastAPI** backend answers drug questions with an OpenAI model, enriches each answer with a RAG pipeline (MecDDI, DrugCentral, Health Canada monographs, PubMed) and checks every response with a validation layer (DDInter, Health Canada DPD, Canada Vigilance, openFDA labels) before it reaches the user. A **Flutter** web app is the user interface.

---

## Project structure

```
eHealth-chatbot-def/
├── backend/                 FastAPI app (main_api.py), auth, RAG, chat history
│   ├── rag_data.db          SQLite knowledge base used by the RAG
│   ├── rag_sources/         Raw MecDDI / DrugCentral files used to build rag_data.db
│   └── .env                 Your secrets (not in the repo, see Setup)
├── frontend/                Flutter app (lib/main.dart, lib/api_client.dart)
├── validator_service.py     Entry point of the validation layer
├── main_runner.py           Validation core (DPD + DDInter + CV + openFDA)
├── source_verification_poc2.py, claim_classifier.py, source_votes.py,
│   verdict.py, risk_assessment.py, language_check.py, language_gate.py
├── ddinter_lookup.py, dpd_lookup.py, cv_lookup.py, fda_label_lookup.py
├── ddinter/  dpd/           Raw data imported into MySQL
└── requirements.txt
```

---

## Requirements

| Tool | Version |
|------|---------|
| Python | 3.10 or newer |
| Flutter SDK | 3.x (Dart ^3.13) with Chrome available as a device |
| MySQL | 8.x, running on `localhost` |
| OpenAI API key | needed for the chatbot answers |

### MySQL databases

The validation layer reads these databases on the local MySQL server (user `root`):

| Database | Content |
|----------|---------|
| `ddinter` | `ddinter_interactions` (from the files in `ddinter/`) |
| `dpd_marketed` | Health Canada Drug Product Database (from the files in `dpd/`) |
| `canada_vigilance` | Canada Vigilance adverse-reaction reports (`cvponline_extract_20260630`) |
| `medical_patients_demo` | Fictional patient records used by the RAG (optional) |

> The Canada Vigilance extract is about 1 GB and is not included in the repository. Download it from the Health Canada Canada Vigilance website before importing it.

---

## Setup (once)

**1. Clone the repository and open the project folder**

```bash
cd eHealth-chatbot-def
```

**2. Create a virtual environment and install the Python packages**

```bash
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

**3. Create the `.env` file with your keys**

Copy `.env.example` into the `backend` folder, rename it to `.env` and fill in your values:

```bash
cp .env.example backend/.env
```

```env
OPENAI_API_KEY=sk-your-key-here
MYSQL_PASSWORD=your-mysql-root-password
```

**4. Install the Flutter packages**

```bash
cd frontend
flutter pub get
cd ..
```

---

## Run the app

You need **two terminals**, both opened in the project root folder (`eHealth-chatbot-def`).

### Terminal 1: backend

```bash
source .venv/bin/activate        # Windows: .venv\Scripts\activate
uvicorn backend.main_api:app --reload
```

The API starts on **http://localhost:8000**. Leave this terminal open.

> Run this command from the project root, not from inside `backend/`, otherwise the `backend.` imports fail.

### Terminal 2: frontend

```bash
cd frontend
flutter run
```

Flutter lists the available devices. **Press `2` to choose Chrome.** The app opens in a new Chrome window and connects to the backend at `http://localhost:8000`.

To stop: press `q` in the Flutter terminal and `Ctrl+C` in the backend terminal.

---

## API endpoints

| Method | Path | Description |
|--------|------|-------------|
| POST | `/register` | Create a patient or clinician account |
| POST | `/login/step1` | Username and password check |
| POST | `/login/step2` | Security question check, returns the access token |
| POST | `/chat` | Send a question to the chatbot (validated answer) |
| POST | `/validate` | Run the validation layer on a text |

Interactive documentation: **http://localhost:8000/docs** while the backend is running.

---

## Troubleshooting

| Problem | Fix |
|---------|-----|
| `ModuleNotFoundError: No module named 'backend'` | Start uvicorn from the project root, not from `backend/` |
| `Access denied for user 'root'` | Check `MYSQL_PASSWORD` in `backend/.env` and that MySQL is running |
| The chatbot answers with an OpenAI error | Check `OPENAI_API_KEY` in `backend/.env` |
| Chrome is not in the Flutter device list | Run `flutter config --enable-web`, then `flutter devices` |
| The app cannot reach the backend | Make sure Terminal 1 is still running on port 8000 |
