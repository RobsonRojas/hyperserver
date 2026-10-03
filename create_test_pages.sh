#!/bin/bash
set -e

OUTPUT_DIR="ai-landing-engine/output"
mkdir -p "$OUTPUT_DIR"

# Generate mock dashboard
DASHBOARD_DIR="$OUTPUT_DIR/dashboard.local"
mkdir -p "$DASHBOARD_DIR"
cat << 'EOF' > "$DASHBOARD_DIR/index.html"
<!DOCTYPE html>
<html>
<head><title>Dashboard</title></head>
<body>
<h1>Custom Domain Configuration</h1>
<input type="text" id="domain" placeholder="Enter domain (e.g., example.com)">
<button onclick="checkDomain()">Configure</button>
<div id="instructions"></div>
<script>
function checkDomain() {
  const domain = document.getElementById('domain').value;
  const parts = domain.split('.');
  const instructions = document.getElementById('instructions');
  if (parts.length > 2) {
    instructions.innerHTML = "Subdomain detected. Please configure a CNAME record pointing to superserver.local";
  } else if (parts.length === 2) {
    instructions.innerHTML = "Root domain detected. Please configure an A record pointing to Edge Host IP";
  } else {
    instructions.innerHTML = "Invalid domain format";
  }
}
</script>
</body>
</html>
EOF

# Generate standard sites
for i in {1..5}; do
    DOMAIN="site${i}.com"
    SITE_DIR="$OUTPUT_DIR/$DOMAIN"
    mkdir -p "$SITE_DIR"
    
    echo "<h1>Welcome to $DOMAIN</h1><link rel=\"stylesheet\" href=\"style.css\"><script src=\"app.js\"></script>" > "$SITE_DIR/index.html"
    echo "body { background-color: #f${i}f${i}f${i}; }" > "$SITE_DIR/style.css"
    echo "console.log('Hello from $DOMAIN');" > "$SITE_DIR/app.js"
done

# Generate mybrand.com
DOMAIN="mybrand.com"
SITE_DIR="$OUTPUT_DIR/$DOMAIN"
mkdir -p "$SITE_DIR"
echo "<h1>Welcome to $DOMAIN</h1><link rel=\"stylesheet\" href=\"style.css\"><script src=\"app.js\"></script>" > "$SITE_DIR/index.html"
echo "body { background-color: #aaaaaa; }" > "$SITE_DIR/style.css"
echo "console.log('Hello from $DOMAIN');" > "$SITE_DIR/app.js"

# Generate promo.mybrand.com
DOMAIN="promo.mybrand.com"
SITE_DIR="$OUTPUT_DIR/$DOMAIN"
mkdir -p "$SITE_DIR"
echo "<h1>Welcome to $DOMAIN</h1><link rel=\"stylesheet\" href=\"style.css\"><script src=\"app.js\"></script>" > "$SITE_DIR/index.html"
echo "body { background-color: #bbbbbb; }" > "$SITE_DIR/style.css"
echo "console.log('Hello from $DOMAIN');" > "$SITE_DIR/app.js"

echo "Test pages created."
