FROM python:3.12-slim
# pywebpush: Web Push needs ECDH + AES-GCM + ES256 signing, which the stdlib doesn't have
# zxing-cpp: draws the loyalty barcodes as SVG on the server (branch barcode-b), one wheel, no system libraries
RUN pip install --no-cache-dir pywebpush==2.5.0 zxing-cpp==3.1.1
