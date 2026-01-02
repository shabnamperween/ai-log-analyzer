# 🔍 AI Log Analyzer & Incident Prediction System

An intelligent, AI-powered log analysis platform that automatically ingests, parses, and analyzes application logs using Machine Learning to detect anomalies and predict potential incidents before they occur.

![Python](https://img.shields.io/badge/Python-3.9+-blue.svg)
![FastAPI](https://img.shields.io/badge/FastAPI-0.100+-green.svg)
![License](https://img.shields.io/badge/License-MIT-yellow.svg)

---

## 🎯 Features

| Feature | Description |
|---------|-------------|
| **📥 Log Ingestion** | REST API & Kafka streaming for real-time log collection |
| **🔄 Multi-Format Parsing** | JSON, Syslog, Apache, and custom log formats |
| **🤖 Anomaly Detection** | ML-based detection using Isolation Forest algorithm |
| **🔮 Incident Prediction** | Time-series analysis with LSTM for proactive alerting |
| **📊 Pattern Recognition** | NLP and clustering to group similar log patterns |
| **🚨 Smart Alerting** | Configurable alerts based on anomaly scores and rules |
| **📈 Dashboard API** | RESTful endpoints for monitoring and visualization |

---

## 🏗️ Architecture

```
┌─────────────────┐     ┌─────────────────┐     ┌─────────────────┐
│  Applications   │────▶│   Log Ingestion │────▶│    Database     │
│  (Java, Python) │     │   (REST/Kafka)  │     │  (PostgreSQL)   │
└─────────────────┘     └─────────────────┘     └─────────────────┘
                                                        │
                        ┌───────────────────────────────┘
                        ▼
┌─────────────────┐     ┌─────────────────┐     ┌─────────────────┐
│  ML Pipeline    │────▶│ Anomaly Detection│────▶│   Alerting      │
│  (Feature Ext.) │     │ (Isolation Forest)│    │   System        │
└─────────────────┘     └─────────────────┘     └─────────────────┘
                                │
                                ▼
                        ┌─────────────────┐
                        │ Incident        │
                        │ Prediction      │
                        │ (LSTM Model)    │
                        └─────────────────┘
```

---

## 🛠️ Tech Stack

| Category | Technologies |
|----------|-------------|
| **Backend** | Python 3.11, FastAPI, SQLAlchemy (async), Pydantic |
| **Database** | PostgreSQL, SQLite, Redis |
| **ML/AI** | scikit-learn, PyTorch, sentence-transformers, NumPy |
| **Streaming** | Apache Kafka |
| **DevOps** | Docker, Docker Compose |
| **API** | REST, OpenAPI/Swagger |

---

## 🚀 Quick Start

### Prerequisites
- Python 3.9+
- Docker & Docker Compose (optional, for full stack)

### Installation

```bash
# Clone the repository
git clone https://github.com/YOUR_USERNAME/ai-log-analyzer.git
cd ai-log-analyzer

# Create virtual environment
python3 -m venv venv
source venv/bin/activate  # On Windows: venv\Scripts\activate

# Install dependencies
pip install -r requirements.txt

# Start the API server
python -m uvicorn src.api.main:app --reload --port 8001
```

### Access the API
- **Swagger UI**: http://localhost:8001/docs
- **Health Check**: http://localhost:8001/health

---

## 📡 API Endpoints

### Log Management
| Method | Endpoint | Description |
|--------|----------|-------------|
| `POST` | `/api/logs/ingest` | Ingest a single log entry |
| `POST` | `/api/logs/ingest/batch` | Ingest multiple logs at once |
| `GET` | `/api/logs` | Query logs with filters |
| `GET` | `/api/logs/{id}` | Get specific log by ID |

### Analytics & Monitoring
| Method | Endpoint | Description |
|--------|----------|-------------|
| `GET` | `/api/stats/dashboard` | Get dashboard statistics |
| `GET` | `/api/alerts` | List all alerts |
| `GET` | `/api/predictions` | Get incident predictions |

---

## 📝 Usage Examples

### Ingest a Log Entry
```bash
curl -X POST "http://localhost:8001/api/logs/ingest" \
  -H "Content-Type: application/json" \
  -d '{
    "message": "Connection timeout after 30s",
    "level": "ERROR",
    "source": "inventory-service",
    "service": "inventory"
  }'
```

### Query Logs
```bash
# Get all ERROR logs
curl "http://localhost:8001/api/logs?level=ERROR"

# Search for specific text
curl "http://localhost:8001/api/logs?search=timeout"

# Filter by service
curl "http://localhost:8001/api/logs?source=inventory-service"
```

---

## 🤖 ML Pipeline

### 1. Feature Extraction
Extracts features from log messages:
- Log level distribution
- Timestamp patterns
- Message length and complexity
- Keyword frequency

### 2. Anomaly Detection
Uses **Isolation Forest** algorithm to identify unusual log patterns:
- Detects sudden spikes in error rates
- Identifies unusual log message patterns
- Flags potential security issues

### 3. Pattern Recognition
Groups similar logs using:
- TF-IDF vectorization
- Sentence embeddings
- DBSCAN clustering

### 4. Incident Prediction
Time-series forecasting with **LSTM** to predict:
- Future error rate trends
- Potential system failures
- Resource exhaustion events

---

## 📁 Project Structure

```
ai-log-analyzer/
├── src/
│   ├── api/
│   │   ├── main.py              # FastAPI application
│   │   └── routes/              # API endpoints
│   ├── models/                  # SQLAlchemy models
│   ├── parsers/                 # Log format parsers
│   ├── ml/                      # Machine learning models
│   ├── consumers/               # Kafka consumers
│   └── config/                  # Configuration
├── scripts/                     # Utility scripts
├── tests/                       # Unit tests
├── docker-compose.yml           # Docker services
├── requirements.txt             # Python dependencies
└── README.md
```

---

## 🔧 Configuration

Create a `.env` file:
```env
DATABASE_URL=sqlite+aiosqlite:///./log_analyzer.db
KAFKA_BOOTSTRAP_SERVERS=localhost:9092
DEBUG=true
```

---

## 🐳 Docker Deployment

```bash
# Start all services (Kafka, PostgreSQL, Redis)
docker-compose up -d

# Run with Docker
docker build -t ai-log-analyzer .
docker run -p 8001:8000 ai-log-analyzer
```

---

## 📊 Sample Results

After ingesting logs from a Java Spring Boot service:

| Metric | Value |
|--------|-------|
| Logs Processed | 201 |
| Errors Detected | 9 |
| Warnings Found | 94 |
| Patterns Identified | 5 |
| Anomalies Flagged | 3 |

---

## 🎯 Use Cases

1. **Microservices Monitoring** - Aggregate logs from multiple services
2. **Incident Response** - Quickly identify root cause of failures
3. **Proactive Alerting** - Get notified before issues become critical
4. **Security Analysis** - Detect unusual access patterns
5. **Performance Optimization** - Identify slow queries and bottlenecks

---

## 🤝 Contributing

Contributions are welcome! Please feel free to submit a Pull Request.

---

## 📄 License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.

---

## 👩‍💻 Author

**Shabnam Perween**

- GitHub: [@shabnam-perween](https://github.com/shabnam-perween)
- LinkedIn: [Shabnam Perween](https://linkedin.com/in/shabnam-perween)

---

## 🙏 Acknowledgments

- FastAPI for the excellent async web framework
- scikit-learn for ML algorithms
- The open-source community
