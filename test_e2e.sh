#!/bin/bash
set -e

echo "Starting E2E Test MVP..."

echo "1. Building Edge Host (C++)"
cd edge-host
cmake .
make
cd ..

echo "2. Setting up Python AI Engine Environment"
cd ai-landing-engine
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
cd ..

echo "3. Running Mock AI Pipeline"
cd ai-landing-engine
python main.py
cd ..

echo "4. Testing complete."
