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

echo "4. Host-based routing: admin, user and site hosts (openspec: add-host-based-routing, 5.5)"
tests/host_routing_smoke.sh edge-host/edge_host
tests/platform_subdomain_smoke.sh edge-host/edge_host
tests/session_surface_smoke.sh edge-host/edge_host
tests/panel_root_smoke.sh edge-host/edge_host

echo "5. Testing complete."
