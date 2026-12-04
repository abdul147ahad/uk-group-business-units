#!/bin/sh
# Pull the Ollama models the pipeline uses, in the build that suits this machine:
#   Apple Silicon (macOS, arm64): the MLX builds (run on the Apple GPU);
#   anything else (NVIDIA, AMD, or CPU only): the standard builds.
# The app picks whichever build Ollama has (settings.model_builds), so nothing else needs changing.
# Sizes are the download sizes in the Ollama library. Set YES=1 to skip the question.
set -eu

if ! command -v ollama >/dev/null 2>&1; then
  echo "Ollama is not installed: get it from https://ollama.com/download, start it, then run make models again."
  exit 1
fi

if [ "$(uname -s)" = "Darwin" ] && [ "$(uname -m)" = "arm64" ]; then
  machine="Apple Silicon: MLX builds"
  models="qwen3.8:27b-mlx|18.2|step E: reads the filing and answers
qwen3.6:35b-mlx|23.1|steps B-C: confirms the key pages, reads the units; step E: checks each answer
bge-m3:latest|1.2|steps B and E: finds pages and passages by meaning"
else
  machine="$(uname -s) $(uname -m): standard builds"
  models="qwen3.8:27b|17.7|step E: reads the filing and answers
qwen3.6:35b|22.6|steps B-C: confirms the key pages, reads the units; step E: checks each answer
bge-m3:latest|1.2|steps B and E: finds pages and passages by meaning"
fi

have=$(ollama list 2>/dev/null | awk 'NR>1 {print $1}')
echo "This machine: $machine"
todo=""
total=0
echo "$models" | while IFS='|' read -r name size what; do
  if echo "$have" | grep -qx "$name"; then status="installed"; else status="to download, $size GB"; fi
  printf '  %-18s %-22s %s\n' "$name" "($status)" "$what"
done
for line in $(echo "$models" | cut -d'|' -f1,2); do
  name=${line%%|*}; size=${line#*|}
  if ! echo "$have" | grep -qx "$name"; then
    todo="$todo $name"
    total=$(awk -v a="$total" -v b="$size" 'BEGIN {print a + b}')
  fi
done
if [ -z "$todo" ]; then
  echo "All models are installed."
  exit 0
fi
echo "To download: about $total GB. The two large models need about 20-25 GB of free memory each (one at a time)."
if [ "${YES:-}" != "1" ]; then
  printf 'Download now? [y/N] '
  read -r answer
  case "$answer" in y | Y | yes) ;; *) echo "Nothing downloaded."; exit 0 ;; esac
fi
for name in $todo; do
  ollama pull "$name"
done
echo "Done. Remove later with: ollama rm$todo"
