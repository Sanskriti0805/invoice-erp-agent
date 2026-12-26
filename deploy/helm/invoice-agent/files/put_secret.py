"""Write the agent's API key into its Kubernetes Secret, using the job's own service account."""
import base64
import json
import os
import ssl
import sys
import urllib.request

SA = "/var/run/secrets/kubernetes.io/serviceaccount"
ns = open(f"{SA}/namespace").read().strip()
token = open(f"{SA}/token").read().strip()
name = os.environ["API_KEY_SECRET"]
url = f"https://kubernetes.default.svc/api/v1/namespaces/{ns}/secrets/{name}"
body = json.dumps({"data": {"api-key": base64.b64encode(sys.argv[1].encode()).decode()}}).encode()
req = urllib.request.Request(url, data=body, method="PATCH", headers={
    "Authorization": f"Bearer {token}", "Content-Type": "application/strategic-merge-patch+json"})
with urllib.request.urlopen(req, context=ssl.create_default_context(cafile=f"{SA}/ca.crt")) as r:
    print("secret updated:", r.status)
