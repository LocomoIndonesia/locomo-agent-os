#!/bin/bash

echo "Waiting for Ollama to be ready..."
until curl -s http://localhost:11434/api/tags > /dev/null; do
  sleep 2
done

echo "Pulling qwen3-embedding:0.6b (AD-015)..."
curl -X POST http://localhost:11434/api/pull -d '{"name": "qwen3-embedding:0.6b"}' &

echo "Ollama initialization triggered in background."
