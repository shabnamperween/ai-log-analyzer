#!/usr/bin/env python3
"""
Script to read real log files from fk-assets-inventory-service
and send them to the AI Log Analyzer.
"""
import httpx
import asyncio
import re
from datetime import datetime
from pathlib import Path
from typing import Optional, Dict, List

API_URL = "http://localhost:8001"
LOG_FILE = "/Users/shabnam.perween/fk-assets-inventory-service/fk-assets-inventory-service.log"

# Regex pattern to parse Java/Spring log format
# Format: 2026-01-01 00:03:51.153  INFO [] 57197 --- [trace=,span=] [thread] logger: message
LOG_PATTERN = re.compile(
    r'^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.\d{3})\s+'  # timestamp
    r'(\w+)\s+'                                           # level (INFO, WARN, ERROR, DEBUG)
    r'\[.*?\]\s+'                                         # marker []
    r'(\d+)\s+'                                           # PID
    r'---\s+'                                             # separator
    r'\[trace=([^,]*),span=([^\]]*)\]\s+'                # trace/span
    r'\[([^\]]+)\]\s+'                                    # thread
    r'([^:]+):\s*'                                        # logger
    r'(.*)$'                                              # message
)


def parse_log_line(line: str) -> Optional[Dict]:
    """Parse a single log line into structured data."""
    match = LOG_PATTERN.match(line.strip())
    if match:
        timestamp_str, level, pid, trace_id, span_id, thread, logger, message = match.groups()
        return {
            "timestamp": timestamp_str,
            "level": level.upper(),
            "pid": pid,
            "trace_id": trace_id if trace_id else None,
            "span_id": span_id if span_id else None,
            "thread": thread,
            "logger": logger.strip(),
            "message": f"{logger.strip()}: {message}",
            "raw_message": message
        }
    return None


def read_log_file(file_path: str, max_lines: int = 500) -> List[Dict]:
    """Read and parse log file."""
    logs = []
    current_log = None
    stack_trace_lines = []
    
    with open(file_path, 'r', encoding='utf-8', errors='ignore') as f:
        for line in f:
            parsed = parse_log_line(line)
            
            if parsed:
                # Save previous log with its stack trace
                if current_log:
                    if stack_trace_lines:
                        current_log["message"] += "\n" + "\n".join(stack_trace_lines[:5])  # Limit stack trace
                        current_log["has_stack_trace"] = True
                    logs.append(current_log)
                
                current_log = parsed
                stack_trace_lines = []
                
                if len(logs) >= max_lines:
                    break
            elif current_log and line.strip():
                # This is a continuation (stack trace)
                stack_trace_lines.append(line.strip())
        
        # Don't forget the last log
        if current_log:
            if stack_trace_lines:
                current_log["message"] += "\n" + "\n".join(stack_trace_lines[:5])
                current_log["has_stack_trace"] = True
            logs.append(current_log)
    
    return logs


async def send_logs_to_analyzer(logs: List[Dict]):
    """Send parsed logs to the AI Log Analyzer API."""
    
    print("=" * 70)
    print("📂 Reading Real Logs from fk-assets-inventory-service")
    print("=" * 70)
    print(f"\n📄 Log file: {LOG_FILE}")
    print(f"📊 Parsed {len(logs)} log entries\n")
    
    # Show log level distribution
    level_counts = {}
    for log in logs:
        level = log.get("level", "UNKNOWN")
        level_counts[level] = level_counts.get(level, 0) + 1
    
    print("📈 Log Level Distribution:")
    for level, count in sorted(level_counts.items()):
        emoji = {"ERROR": "🔴", "WARN": "🟡", "INFO": "🟢", "DEBUG": "⚪"}.get(level, "⚫")
        print(f"   {emoji} {level}: {count}")
    
    async with httpx.AsyncClient(timeout=30.0) as client:
        # Check if API is running
        try:
            health = await client.get(f"{API_URL}/health")
            print(f"\n✅ AI Log Analyzer is running: {health.json()['status']}")
        except Exception as e:
            print(f"\n❌ AI Log Analyzer not running at {API_URL}")
            print(f"   Start it with: python -m uvicorn src.api.main:app --port 8001")
            return
        
        # Prepare logs for API
        api_logs = []
        for log in logs:
            api_logs.append({
                "message": log["message"],
                "level": log["level"],
                "source": "fk-assets-inventory-service",
                "service": "inventory",
                "hostname": "local-dev",
                "environment": "development",
                "metadata": {
                    "pid": log.get("pid"),
                    "thread": log.get("thread"),
                    "logger": log.get("logger"),
                    "trace_id": log.get("trace_id"),
                    "span_id": log.get("span_id"),
                    "has_stack_trace": log.get("has_stack_trace", False),
                }
            })
        
        # Send in batches of 50
        batch_size = 50
        total_sent = 0
        
        print(f"\n📤 Sending logs to AI Log Analyzer (batch size: {batch_size})...\n")
        
        for i in range(0, len(api_logs), batch_size):
            batch = api_logs[i:i + batch_size]
            try:
                response = await client.post(
                    f"{API_URL}/api/logs/ingest/batch",
                    json={"logs": batch}
                )
                if response.status_code in (200, 201):
                    total_sent += len(batch)
                    print(f"   ✅ Batch {i//batch_size + 1}: Sent {len(batch)} logs")
                else:
                    print(f"   ⚠️ Batch {i//batch_size + 1}: Failed - {response.text}")
            except Exception as e:
                print(f"   ❌ Batch {i//batch_size + 1}: Error - {e}")
        
        print(f"\n{'=' * 70}")
        print(f"✅ SUCCESS! Sent {total_sent} real logs to AI Log Analyzer")
        print("=" * 70)
        
        # Query back to verify
        print("\n📊 Verifying ingested logs...\n")
        
        response = await client.get(f"{API_URL}/api/logs", params={
            "source": "fk-assets-inventory-service",
            "limit": 5
        })
        result = response.json()
        print(f"Total logs in database: {result.get('total', 'N/A')}")
        
        # Show sample of ingested logs
        print("\n📋 Sample of ingested logs:")
        for log in result.get("data", [])[:5]:
            level_emoji = {"ERROR": "🔴", "WARN": "🟡", "INFO": "🟢", "DEBUG": "⚪"}.get(log["level"], "⚫")
            msg = log["message"][:80] + "..." if len(log["message"]) > 80 else log["message"]
            print(f"   {level_emoji} [{log['level']}] {msg}")
        
        print(f"\n🌐 View all logs: http://localhost:8001/docs")
        print("   Try: GET /api/logs?source=fk-assets-inventory-service")
        print("   Try: GET /api/logs?level=ERROR")
        print("   Try: GET /api/logs?search=zookeeper")


async def main():
    """Main entry point."""
    # Check if log file exists
    if not Path(LOG_FILE).exists():
        print(f"❌ Log file not found: {LOG_FILE}")
        return
    
    # Read and parse logs
    print("📖 Reading log file...")
    logs = read_log_file(LOG_FILE, max_lines=200)  # Limit to 200 logs for demo
    
    if not logs:
        print("❌ No logs could be parsed from the file")
        return
    
    # Send to analyzer
    await send_logs_to_analyzer(logs)


if __name__ == "__main__":
    asyncio.run(main())

