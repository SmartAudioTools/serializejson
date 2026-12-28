#!/bin/bash
# Refuse une publication dont le tag ne correspond pas à la version en tête de
# CHANGELOG.rst (première ligne « Version x.y.z », celle que lit setup.py).
# Usage : scripts/controle_version_tag.sh v0.4.0   (la CI passe GITHUB_REF_NAME)
# CHANGELOG.rst est en CRLF : le \r est retiré avant comparaison.
set -euo pipefail

DEPOT="$(cd "$(dirname "$0")/.." && pwd)"
tag="${1:?usage : $0 <tag>, ex. v0.4.0}"
attendue="$(tr -d '\r' < "$DEPOT/CHANGELOG.rst" | grep -m1 '^Version ' | sed 's/^Version //; s/[[:space:]]*$//')" || true

if [ -z "$attendue" ]; then
    echo "::error::aucune ligne « Version » dans CHANGELOG.rst" >&2
    exit 1
fi
if [ "${tag#v}" != "$attendue" ]; then
    echo "::error::tag $tag ≠ version $attendue en tête de CHANGELOG.rst" >&2
    exit 1
fi
echo "tag $tag = CHANGELOG.rst $attendue"
