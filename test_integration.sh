#!/bin/bash
set -e

PORT=8080

# Ensure edge_host is running. If not, start it in the background.
if ! pgrep -f "edge_host" > /dev/null; then
    echo "edge_host is not running. Starting it..."
    cd /tmp/superserver_deploy/current
    ./edge-host/edge_host --port $PORT &
    SERVER_PID=$!
    # give it a second to bind
    sleep 2
else
    echo "edge_host is already running."
fi

echo "Running integration tests..."
FAILED=0

for i in {1..5}; do
    DOMAIN="site${i}.com"
    echo "Testing $DOMAIN ..."
    
    # Check index.html
    CONTENT=$(curl -s -H "Host: $DOMAIN" http://localhost:$PORT/index.html || true)
    if [[ "$CONTENT" == *"<h1>Welcome to $DOMAIN</h1>"* ]]; then
        echo "  [OK] index.html served correctly."
    else
        echo "  [FAIL] index.html failed. Content: $CONTENT"
        FAILED=1
    fi

    # Check style.css
    CONTENT=$(curl -s -H "Host: $DOMAIN" http://localhost:$PORT/style.css || true)
    if [[ "$CONTENT" == *"background-color: #f${i}f${i}f${i}"* ]]; then
        echo "  [OK] style.css served correctly."
    else
        echo "  [FAIL] style.css failed. Content: $CONTENT"
        FAILED=1
    fi

    # Check app.js
    CONTENT=$(curl -s -H "Host: $DOMAIN" http://localhost:$PORT/app.js || true)
    if [[ "$CONTENT" == *"console.log('Hello from $DOMAIN');"* ]]; then
        echo "  [OK] app.js served correctly."
    else
        echo "  [FAIL] app.js failed. Content: $CONTENT"
        FAILED=1
    fi
done

# Test custom root domain
DOMAIN="mybrand.com"
echo "Testing $DOMAIN ..."
CONTENT=$(curl -s -H "Host: $DOMAIN" http://localhost:$PORT/index.html || true)
if [[ "$CONTENT" == *"<h1>Welcome to $DOMAIN</h1>"* ]]; then
    echo "  [OK] index.html served correctly for root domain."
else
    echo "  [FAIL] index.html failed. Content: $CONTENT"
    FAILED=1
fi

# Test custom subdomain
DOMAIN="promo.mybrand.com"
echo "Testing $DOMAIN ..."
CONTENT=$(curl -s -H "Host: $DOMAIN" http://localhost:$PORT/index.html || true)
if [[ "$CONTENT" == *"<h1>Welcome to $DOMAIN</h1>"* ]]; then
    echo "  [OK] index.html served correctly for subdomain."
else
    echo "  [FAIL] index.html failed. Content: $CONTENT"
    FAILED=1
fi

# Test unmapped domain
DOMAIN="unknown.com"
echo "Testing $DOMAIN ..."
STATUS=$(curl -s -o /dev/null -w "%{http_code}" -H "Host: $DOMAIN" http://localhost:$PORT/index.html || true)
if [[ "$STATUS" == "404" ]]; then
    echo "  [OK] Correctly returned 404 for unmapped domain."
else
    echo "  [FAIL] Unmapped domain returned status: $STATUS"
    FAILED=1
fi

if [ "$FAILED" -eq 1 ]; then
    echo "Integration tests FAILED."
    exit 1
else
    echo "Integration tests PASSED."
fi
