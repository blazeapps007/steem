# Isolated quantum-attack demo for the Steem PQ migration study.
#
# This image is SELF-CONTAINED and has nothing to do with the Steem C++ build.
# It installs Python + Qiskit and runs a Shor's-algorithm attack on a toy
# elliptic curve. See README.md for scope and honest limitations.
#
#   docker build -t pq-attack-demo docs/pq-migration/prototype/
#   docker run --rm pq-attack-demo                          # full attack demo
#   docker run --rm pq-attack-demo attack_demo.py 12345     # fixed seed
#   docker run --rm pq-attack-demo classical_baseline.py    # classical baseline

FROM python:3.12-slim

# Pinned for reproducibility (Qiskit 1.x API used in shor_ecdlp.py).
RUN pip install --no-cache-dir \
        "qiskit==1.2.4" \
        "qiskit-aer==0.15.1" \
        "numpy==1.26.4"

WORKDIR /demo
COPY toy_ecdsa.py shor_ecdlp.py attack_demo.py classical_baseline.py ./

# Default: run the full public-key -> private-key -> forged-signature attack.
# Override the CMD to run a different script (e.g. classical_baseline.py).
ENTRYPOINT ["python"]
CMD ["attack_demo.py"]
