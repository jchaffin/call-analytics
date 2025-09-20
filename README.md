# QA Voice Agent – Post Call Analytics (Amazon-style)

A complete analytics system for AI voice agents featuring automated transcript analysis, real-time dashboard, and comprehensive reporting.

## System Architecture

```
Next.js Dashboard ↔ FastAPI Backend ↔ DB
                   │
                   ▼
            Python QA Agent Module
```

## Quick Start

This will start:
- **FastAPI Backend**: http://localhost:8000 (API docs: http://localhost:8000/docs)
- **Next.js Dashboard**: http://localhost:3000

```bash
# Clone and navigate to the project
cd /Users/jacobchaffin/Developer/flip

# Run the startup script (starts both backend and dashboard)
./scripts/start.sh
```

## Features

- **Transcript Analysis**: Intent detection, resolution analysis, automation classification, QA scoring, conversation metrics
- **Dashboard Analytics**: Real-time KPIs, interactive charts, detailed tables, file upload with drag-and-drop, live updates
- **API Endpoints**:
  - FastAPI Backend (`http://localhost:8000`): `/analyze`, `/analyze/file`, `/analytics`
  - Next.js Dashboard (`http://localhost:3000`): `/api/analyze`, `/api/analytics`

## Project Structure

```
├── qa_agent/           # Python analysis module
│   ├── cli.py         # Command line interface
│   ├── analysis.py    # Core analysis logic
│   ├── baseline.py    # Heuristic analysis
│   ├── schemas.py     # Data models
│   └── llm_client.py  # LLM integration
├── backend/           # FastAPI backend
│   └── main.py        # API server
├── dashboard/         # Next.js frontend
│   ├── app/          # Next.js app router
│   ├── prisma/       # Database schema
│   └── lib/          # Database utilities
├── data/             # Sample transcripts
├── outputs/          # Analysis results
├── notebooks/        # Jupyter reports
└── requirements.txt  # Python dependencies
```

## Manual Setup

### Backend Setup

```bash
pip install -r requirements.txt
python backend/main.py
```

### Frontend Setup

```bash
cd dashboard
npm install
npm run dev
```

## Data Formats

### Transcript Input (.txt)

```
Agent: Hi, thanks for calling Nike. How can I help you today?
Customer: I need to check my order status.
Agent: I'd be happy to help with that. What's your order number?
```

### Transcript Input (.json)

```json
{
  "call_id": "call-123",
  "turns": [
    {"idx": 0, "speaker": "AGENT", "text": "Hello, how can I help?"},
    {"idx": 1, "speaker": "CUSTOMER", "text": "Order status please"}
  ]
}
```

### Analysis Output

```json
{
  "call_id": "call-123",
  "classification": {
    "automation_type": "Automated",
    "resolution_status": "Successful",
    "intent": "Order Status"
  },
  "qa_scores": {
    "understanding": 0.95,
    "resolution": 0.90,
    "empathy": 0.85
  },
  "summary_short": "Order Status: Automated, Successful."
}
```

## Database Schema

The system uses PostgreSQL with Prisma ORM:

- **Transcripts**: Raw transcript content and metadata
- **Analytics**: Structured analysis results with relationships
- **Categories**: Call classification categories
- **QA Scores**: Quality assessment metrics
- **Metrics**: Conversation analytics

### Database Configuration

**Local Development:**

```bash
DATABASE_URL="postgresql://flip_user:flip_password@localhost:5432/flip_qa?schema=public"
```

**Production:**

```bash
DATABASE_URL="postgresql://username:password@hostname:5432/database_name?schema=public"
```

## Configuration

### Environment Variables

Create `.env` files as needed:

**Root `.env`** (for Python analysis):

```bash
OPENAI_API_KEY=your_key_here
ANTHROPIC_API_KEY=your_key_here
```

**Dashboard `.env.local`** (for Next.js):

```bash
FASTAPI_URL=http://localhost:8000
DATABASE_URL="postgresql://flip_user:flip_password@localhost:5432/flip_qa?schema=public"
```

## Testing

### Upload Test Transcripts

Use sample transcripts in the `data/` directory:

```bash
python -m qa_agent.cli analyze \
  --input data/nike_calls.jsonl \
  --out outputs \
  --model baseline
```

### API Testing

```bash
curl http://localhost:8000

curl -X POST http://localhost:8000/analyze \
  -H "Content-Type: application/json" \
  -d '{"call_id": "test", "turns": [{"idx": 0, "speaker": "AGENT", "text": "Hello"}]}'
```

## Analytics & Reporting

### Jupyter Notebook Reports

```bash
python -m ipykernel install --user --name flip-qa
jupyter notebook notebooks/report.ipynb
```

### Database Management

```bash
cd dashboard
npm run db:studio
npx prisma migrate reset
```

## Docker Setup (PostgreSQL Database)

Docker runs a **PostgreSQL database** for local development. The application deploys to Vercel with database connections.

### Database Setup

```bash
docker-compose up -d
docker-compose ps
docker-compose down
docker-compose logs -f
docker exec -it flip-db psql -U flip_user -d flip_qa
```

### Local Development with Database

```bash
docker-compose -f docker-compose.db.yml up -d
cd backend && python main.py
cd dashboard && npm run dev
```

### Troubleshooting Database

```bash
docker-compose ps
docker-compose logs db
docker-compose down
rm -f dashboard/prisma/dev.db
docker-compose up -d
```

## Deployment to Vercel

### Pre-Deployment Setup

1. Install Vercel CLI and login:

```bash
npm install -g vercel
vercel login
```

2. Set environment variables in Vercel dashboard for backend and frontend.

### Deployment Steps

- Deploy backend:

```bash
cd backend
vercel --prod
```

- Deploy frontend:

```bash
cd ../dashboard
vercel --prod
```

### Environment Variables

#### Backend

```
PYTHONPATH=/var/task
OUTPUTS_PATH=/tmp
FRONTEND_URL=https://your-frontend.vercel.app
```

#### Frontend

```
FASTAPI_URL=https://your-backend.vercel.app
NODE_ENV=production
```

### CORS Configuration

Update `backend/main.py` CORS settings:

```python
allow_origins=[
    "http://localhost:3000",
    "http://localhost:3001",
    "https://*.vercel.app",
    "https://your-custom-domain.com",
    os.getenv("FRONTEND_URL", ""),
]
```

### Troubleshooting Deployment

- Check backend logs:

```bash
vercel logs your-backend-url
```

- Check frontend logs:

```bash
vercel logs your-frontend-url
```

- Verify API connectivity and CORS settings.

## Contributing

1. Extend `qa_agent/analysis.py` for transcript analysis.
2. Modify `dashboard/app/ui/` for dashboard features.
3. Update `backend/main.py` for API endpoints.
4. Edit `dashboard/prisma/schema.prisma` for database schema.

## License

For demonstration purposes.
