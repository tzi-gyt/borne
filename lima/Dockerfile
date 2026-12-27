# Colima: colima start && docker build -t borne -f lima/Dockerfile . && docker run --rm -it -v "$PWD":/borne borne
FROM ubuntu:24.04
RUN apt-get update && apt-get install -y --no-install-recommends clang lld llvm nasm python3 libc6-dev && rm -rf /var/lib/apt/lists/*
WORKDIR /borne
ENV PATH="/borne:$PATH"
CMD ["bash"]
