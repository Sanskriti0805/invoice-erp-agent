# Run the chart on a laptop

A one-node Kubernetes cluster inside Docker ([kind](https://kind.sigs.k8s.io)), with the model
staying on the laptop's GPU through Ollama.

```bash
# 1. the agent's image
docker build -f deploy/Dockerfile -t invoice-agent:0.2.1 .

# 2. the cluster
kind create cluster --config deploy/kind/cluster.yaml

# 3. put the images into the cluster's node (no registry needed)
for img in invoice-agent:0.2.1 postgres:16 odoo:20.0; do
  docker save "$img" | docker exec -i invoice-agent-control-plane \
    ctr --namespace=k8s.io images import --digests --snapshotter=overlayfs -
done

# 4. the chart needs its own copy of the seed data
cp data/master.json erp/seed.py deploy/helm/invoice-agent/files/

# 5. install: agent, watchdog, and a demo Odoo + Postgres that seeds itself (about 3 minutes)
helm install demo deploy/helm/invoice-agent
kubectl get pods -w

# 6. reach the agent from the laptop
kubectl port-forward svc/demo-invoice-agent 8080:8080
curl http://127.0.0.1:8080/health
curl -X PUT --data-binary @testset/practice/P02.pdf http://127.0.0.1:8080/invoices/P02.pdf
```

`bash deploy/kind/reset.sh` puts the demo ERP and the queue back to the freshly seeded state in
about 17 seconds. `kind delete cluster --name invoice-agent` removes everything.

Step 3 is not `kind load docker-image` because that fails with Docker Desktop's image store
("content digest ... not found"); see the README's "What broke" section.

The Odoo administrator password is generated at install:

```bash
kubectl get secret demo-invoice-agent-credentials -o jsonpath='{.data.odoo-admin-password}' | base64 -d
```
