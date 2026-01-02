#!/usr/bin/env python3
"""
Script to simulate logs from fk-assets-inventory-service and send to AI Log Analyzer.
This shows how your Java service logs would look in the system.
"""
import httpx
import asyncio
from datetime import datetime
import random

API_URL = "http://localhost:8001"

# Sample logs that your inventory service might generate
INVENTORY_LOGS = [
    # Normal operations
    {"level": "INFO", "message": "InventoryController - [trace.id=abc123] - GET /api/v1/inventory/warehouses completed in 45ms"},
    {"level": "INFO", "message": "InventoryService - [trace.id=abc124] - Fetching ATP for warehouse WH001"},
    {"level": "INFO", "message": "CacheManager - [trace.id=abc125] - Redis cache hit for key: inventory:zone:NORTH"},
    {"level": "DEBUG", "message": "QueryExecutor - [trace.id=abc126] - Executing query on shard7"},
    {"level": "INFO", "message": "InventoryRepository - [trace.id=abc127] - Found 156 items in warehouse WH002"},
    
    # Warnings
    {"level": "WARN", "message": "ConnectionPool - [trace.id=abc128] - Pool exhausted, waiting for connection"},
    {"level": "WARN", "message": "CacheManager - [trace.id=abc129] - Redis connection timeout, falling back to DB"},
    {"level": "WARN", "message": "InventoryService - [trace.id=abc130] - Slow query detected: 2.5s for warehouse lookup"},
    
    # Errors
    {"level": "ERROR", "message": "InventoryController - [trace.id=abc131] - Failed to fetch inventory: Connection refused to database"},
    {"level": "ERROR", "message": "QueryExecutor - [trace.id=abc132] - Query timeout after 30s on shard8"},
    {"level": "ERROR", "message": "InventoryService - [trace.id=abc133] - NullPointerException at InventoryMapper.java:45"},
    {"level": "ERROR", "message": "HTTPClient - [trace.id=abc134] - Failed to call downstream service: 503 Service Unavailable"},
]


async def send_inventory_logs():
    """Send simulated inventory service logs to AI Log Analyzer."""
    
    print("=" * 60)
    print("🏭 Sending fk-assets-inventory-service logs to AI Analyzer")
    print("=" * 60)
    
    async with httpx.AsyncClient(timeout=10.0) as client:
        # First check if API is running
        try:
            health = await client.get(f"{API_URL}/health")
            print(f"✅ AI Log Analyzer is running: {health.json()['status']}\n")
        except Exception as e:
            print(f"❌ AI Log Analyzer not running at {API_URL}")
            print(f"   Start it with: python -m uvicorn src.api.main:app --port 8001")
            return
        
        # Send batch of logs
        logs_to_send = []
        for log in INVENTORY_LOGS:
            logs_to_send.append({
                "message": log["message"],
                "level": log["level"],
                "source": "fk-assets-inventory-service",
                "service": "inventory",
                "hostname": "inventory-pod-1",
                "environment": "development",
            })
        
        print(f"📤 Sending {len(logs_to_send)} logs from inventory service...\n")
        
        # Send as batch
        try:
            response = await client.post(
                f"{API_URL}/api/logs/ingest/batch",
                json={"logs": logs_to_send}
            )
            result = response.json()
            print(f"✅ Batch ingestion: {result}\n")
        except Exception as e:
            print(f"⚠️ Batch failed, trying individual logs: {e}")
            for log_data in logs_to_send:
                try:
                    response = await client.post(f"{API_URL}/api/logs/ingest", json=log_data)
                    print(f"  ✅ Sent: [{log_data['level']}] {log_data['message'][:50]}...")
                except Exception as e2:
                    print(f"  ❌ Failed: {e2}")
        
        # Now query the logs
        print("\n" + "=" * 60)
        print("📊 Querying logs for fk-assets-inventory-service")
        print("=" * 60 + "\n")
        
        # Get all inventory logs
        response = await client.get(f"{API_URL}/api/logs", params={"source": "fk-assets-inventory-service"})
        logs = response.json()
        print(f"📋 Found {logs.get('total', len(logs.get('logs', [])))} logs from inventory service\n")
        
        # Get ERROR logs only
        response = await client.get(f"{API_URL}/api/logs", params={
            "source": "fk-assets-inventory-service",
            "level": "ERROR"
        })
        error_logs = response.json()
        print(f"🔴 ERROR logs: {error_logs.get('total', len(error_logs.get('logs', [])))}")
        
        # Get WARNING logs
        response = await client.get(f"{API_URL}/api/logs", params={
            "source": "fk-assets-inventory-service",
            "level": "WARN"
        })
        warn_logs = response.json()
        print(f"🟡 WARNING logs: {warn_logs.get('total', len(warn_logs.get('logs', [])))}")
        
        # Get dashboard stats
        print("\n" + "=" * 60)
        print("📈 Dashboard Stats")
        print("=" * 60 + "\n")
        
        response = await client.get(f"{API_URL}/api/stats/dashboard")
        stats = response.json()
        print(f"Total logs: {stats.get('total_logs', 'N/A')}")
        print(f"Error count: {stats.get('error_count', 'N/A')}")
        print(f"Warning count: {stats.get('warning_count', 'N/A')}")
        
        print("\n" + "=" * 60)
        print("✅ SUCCESS! Your inventory service logs are now in AI Log Analyzer!")
        print("=" * 60)
        print("\n🌐 View in browser: http://localhost:8001/docs")
        print("   - Try GET /api/logs?source=fk-assets-inventory-service")
        print("   - Try GET /api/logs?level=ERROR")
        print("   - Try GET /api/stats/dashboard")


if __name__ == "__main__":
    asyncio.run(send_inventory_logs())

