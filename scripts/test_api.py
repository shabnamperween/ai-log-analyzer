#!/usr/bin/env python3
"""
Comprehensive API Test Script for AI Log Analyzer.
Tests all endpoints and simulates real-world scenarios.
"""

import asyncio
import random
import time
from datetime import datetime
from typing import Any, Dict, List

import httpx

API_BASE = "http://localhost:8001"


class LogAnalyzerTester:
    """Test suite for the AI Log Analyzer API."""

    def __init__(self, base_url: str = API_BASE):
        self.base_url = base_url
        self.client = httpx.Client(timeout=30.0)
        self.results: List[Dict[str, Any]] = []

    def log_result(self, test_name: str, passed: bool, details: str = ""):
        """Log a test result."""
        status = "✅ PASS" if passed else "❌ FAIL"
        print(f"{status} | {test_name}")
        if details:
            print(f"       └─ {details}")
        self.results.append({"test": test_name, "passed": passed, "details": details})

    def test_health(self) -> bool:
        """Test health endpoint."""
        try:
            response = self.client.get(f"{self.base_url}/health")
            data = response.json()
            passed = data.get("status") == "healthy"
            self.log_result("Health Check", passed, f"Status: {data.get('status')}")
            return passed
        except Exception as e:
            self.log_result("Health Check", False, str(e))
            return False

    def test_ingest_single_log(self) -> bool:
        """Test single log ingestion."""
        try:
            log = {
                "message": f"Test log at {datetime.now().isoformat()}",
                "level": "INFO",
                "source": "test-script",
                "service": "testing",
            }
            response = self.client.post(f"{self.base_url}/api/logs/ingest", json=log)
            data = response.json()
            passed = data.get("status") == "created"
            self.log_result("Single Log Ingestion", passed, f"Log ID: {data.get('log_id', 'N/A')}")
            return passed
        except Exception as e:
            self.log_result("Single Log Ingestion", False, str(e))
            return False

    def test_ingest_batch_logs(self) -> bool:
        """Test batch log ingestion."""
        try:
            logs = {
                "logs": [
                    {"message": "Batch test log 1", "level": "INFO", "source": "batch-test", "service": "testing"},
                    {"message": "Batch test log 2", "level": "WARNING", "source": "batch-test", "service": "testing"},
                    {"message": "Batch test log 3", "level": "ERROR", "source": "batch-test", "service": "testing"},
                ]
            }
            response = self.client.post(f"{self.base_url}/api/logs/ingest/batch", json=logs)
            data = response.json()
            passed = data.get("status") == "created"
            self.log_result("Batch Log Ingestion", passed, data.get("message", ""))
            return passed
        except Exception as e:
            self.log_result("Batch Log Ingestion", False, str(e))
            return False

    def test_query_logs(self) -> bool:
        """Test log querying."""
        try:
            response = self.client.get(f"{self.base_url}/api/logs", params={"limit": 10})
            data = response.json()
            passed = "data" in data and "total" in data
            self.log_result("Query Logs", passed, f"Total logs: {data.get('total', 0)}")
            return passed
        except Exception as e:
            self.log_result("Query Logs", False, str(e))
            return False

    def test_filter_by_level(self) -> bool:
        """Test filtering logs by level."""
        try:
            response = self.client.get(f"{self.base_url}/api/logs", params={"level": "ERROR"})
            data = response.json()
            passed = all(log.get("level") == "ERROR" for log in data.get("data", []))
            self.log_result("Filter by Level", passed, f"Found {data.get('total', 0)} ERROR logs")
            return passed
        except Exception as e:
            self.log_result("Filter by Level", False, str(e))
            return False

    def test_dashboard_stats(self) -> bool:
        """Test dashboard statistics."""
        try:
            response = self.client.get(f"{self.base_url}/api/stats/dashboard")
            data = response.json()
            passed = "logs" in data and "alerts" in data
            logs_info = data.get("logs", {})
            self.log_result(
                "Dashboard Stats",
                passed,
                f"Total: {logs_info.get('total', 0)}, Errors: {logs_info.get('errors', 0)}",
            )
            return passed
        except Exception as e:
            self.log_result("Dashboard Stats", False, str(e))
            return False

    def test_logs_by_level(self) -> bool:
        """Test logs grouped by level."""
        try:
            response = self.client.get(f"{self.base_url}/api/stats/logs/by-level")
            data = response.json()
            passed = "by_level" in data
            levels = data.get("by_level", {})
            self.log_result("Logs by Level", passed, f"Levels: {levels}")
            return passed
        except Exception as e:
            self.log_result("Logs by Level", False, str(e))
            return False

    def test_logs_by_service(self) -> bool:
        """Test logs grouped by service."""
        try:
            response = self.client.get(f"{self.base_url}/api/stats/logs/by-service")
            data = response.json()
            passed = "services" in data
            count = len(data.get("services", []))
            self.log_result("Logs by Service", passed, f"Found {count} services")
            return passed
        except Exception as e:
            self.log_result("Logs by Service", False, str(e))
            return False

    def test_search_logs(self) -> bool:
        """Test searching logs by text."""
        try:
            # First ingest a log with specific text
            self.client.post(
                f"{self.base_url}/api/logs/ingest",
                json={"message": "UNIQUE_SEARCH_TEST_12345", "level": "INFO", "source": "search-test"},
            )
            # Then search for it
            response = self.client.get(f"{self.base_url}/api/logs", params={"search": "UNIQUE_SEARCH_TEST"})
            data = response.json()
            passed = data.get("total", 0) > 0
            self.log_result("Search Logs", passed, f"Found {data.get('total', 0)} matching logs")
            return passed
        except Exception as e:
            self.log_result("Search Logs", False, str(e))
            return False

    def simulate_incident(self) -> bool:
        """Simulate an incident with multiple error logs."""
        print("\n🚨 Simulating Database Incident...")
        try:
            incident_logs = {
                "logs": [
                    {"message": "Database connection pool exhausted", "level": "ERROR", "source": "db-pool", "service": "database"},
                    {"message": "Query timeout after 30000ms", "level": "ERROR", "source": "db-pool", "service": "database"},
                    {"message": "Failed to acquire database connection", "level": "ERROR", "source": "db-pool", "service": "database"},
                    {"message": "Circuit breaker triggered for database", "level": "CRITICAL", "source": "resilience", "service": "database"},
                    {"message": "Failover to replica initiated", "level": "WARNING", "source": "db-failover", "service": "database"},
                    {"message": "All requests timing out", "level": "CRITICAL", "source": "api-gateway", "service": "gateway"},
                    {"message": "Health check failed for database service", "level": "ERROR", "source": "health-monitor", "service": "monitoring"},
                ]
            }
            response = self.client.post(f"{self.base_url}/api/logs/ingest/batch", json=incident_logs)
            passed = response.json().get("status") == "created"
            self.log_result("Simulate Incident", passed, "7 incident logs created")
            return passed
        except Exception as e:
            self.log_result("Simulate Incident", False, str(e))
            return False

    def generate_traffic(self, count: int = 50) -> bool:
        """Generate realistic log traffic."""
        print(f"\n📊 Generating {count} realistic logs...")
        
        services = ["auth-service", "payment-service", "order-service", "notification-service", "inventory-service"]
        levels = ["INFO", "INFO", "INFO", "INFO", "WARNING", "WARNING", "ERROR"]  # Weighted
        
        messages = {
            "INFO": [
                "Request processed successfully in {time}ms",
                "User {user} authenticated successfully",
                "Order #{order} created",
                "Email sent to {email}",
                "Cache hit for key {key}",
            ],
            "WARNING": [
                "Slow query detected: {time}ms",
                "High memory usage: {pct}%",
                "Rate limit approaching for client {client}",
                "Retry attempt {n} for request",
            ],
            "ERROR": [
                "Failed to process payment: {error}",
                "Connection timeout to external service",
                "Invalid request payload from client {client}",
                "Database query failed: {error}",
            ],
        }

        try:
            logs = []
            for _ in range(count):
                level = random.choice(levels)
                service = random.choice(services)
                msg_template = random.choice(messages[level])
                
                # Fill in placeholders
                msg = msg_template.format(
                    time=random.randint(10, 5000),
                    user=f"user_{random.randint(1000, 9999)}",
                    order=random.randint(10000, 99999),
                    email=f"user{random.randint(1, 100)}@example.com",
                    key=f"cache_key_{random.randint(1, 100)}",
                    pct=random.randint(70, 99),
                    client=f"client_{random.randint(1, 50)}",
                    n=random.randint(1, 5),
                    error=random.choice(["timeout", "connection_refused", "invalid_data"]),
                )
                
                logs.append({
                    "message": msg,
                    "level": level,
                    "source": service,
                    "service": service.replace("-service", ""),
                })

            # Send in batches of 20
            for i in range(0, len(logs), 20):
                batch = logs[i:i+20]
                self.client.post(f"{self.base_url}/api/logs/ingest/batch", json={"logs": batch})
                print(f"  Sent batch {i//20 + 1}/{(len(logs)-1)//20 + 1}")

            self.log_result("Generate Traffic", True, f"{count} logs generated")
            return True
        except Exception as e:
            self.log_result("Generate Traffic", False, str(e))
            return False

    def print_summary(self):
        """Print test summary."""
        passed = sum(1 for r in self.results if r["passed"])
        total = len(self.results)
        
        print("\n" + "=" * 50)
        print("📋 TEST SUMMARY")
        print("=" * 50)
        print(f"   Passed: {passed}/{total}")
        print(f"   Failed: {total - passed}/{total}")
        print("=" * 50)

        # Print final stats
        try:
            response = self.client.get(f"{self.base_url}/api/stats/dashboard")
            stats = response.json()
            logs = stats.get("logs", {})
            print("\n📊 FINAL DATABASE STATE:")
            print(f"   Total Logs:    {logs.get('total', 0)}")
            print(f"   Errors:        {logs.get('errors', 0)}")
            print(f"   Error Rate:    {logs.get('error_rate', 0)}%")
            print(f"   Anomalies:     {logs.get('anomalies', 0)}")
        except Exception:
            pass

    def run_all_tests(self):
        """Run all tests."""
        print("=" * 50)
        print("🧪 AI LOG ANALYZER - API TEST SUITE")
        print("=" * 50)
        print(f"   Target: {self.base_url}")
        print(f"   Time:   {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
        print("=" * 50 + "\n")

        # Basic tests
        print("📌 BASIC TESTS")
        print("-" * 40)
        self.test_health()
        self.test_ingest_single_log()
        self.test_ingest_batch_logs()
        self.test_query_logs()
        self.test_filter_by_level()
        self.test_search_logs()

        # Stats tests
        print("\n📌 STATISTICS TESTS")
        print("-" * 40)
        self.test_dashboard_stats()
        self.test_logs_by_level()
        self.test_logs_by_service()

        # Simulation tests
        print("\n📌 SIMULATION TESTS")
        print("-" * 40)
        self.simulate_incident()
        self.generate_traffic(50)

        # Summary
        self.print_summary()


def main():
    tester = LogAnalyzerTester()
    tester.run_all_tests()


if __name__ == "__main__":
    main()

