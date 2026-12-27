#!/usr/bin/env bash
# Publica os relatórios do CI no ramo "ci-relatorios" (sempre um commit só, sem histórico,
# para não inchar o repositório). uso: ci_publica.sh <pasta-com-relatorios> <linux|windows>
set -u
src="$1"; nome="$2"
[ -d "$src" ] || { echo "sem relatórios em $src"; exit 0; }
tmp="$(mktemp -d)"
# traz o que o outro job já publicou, se houver
if git ls-remote --exit-code --heads origin ci-relatorios >/dev/null 2>&1; then
  git fetch -q --depth 1 origin ci-relatorios && git archive FETCH_HEAD | tar -x -C "$tmp"
fi
rm -rf "${tmp:?}/$nome"; mkdir -p "$tmp/$nome"
cp -r "$src"/. "$tmp/$nome/"
{ echo "run: ${GITHUB_RUN_NUMBER:-?}"; echo "sha: ${GITHUB_SHA:-?}"; echo "quando: $(date -u +%FT%TZ)"; } > "$tmp/$nome/RUN.txt"
cd "$tmp" || exit 0
git init -q .
git checkout -q --orphan ci-relatorios
git add -A
git -c user.name="github-actions[bot]" -c user.email="41898282+github-actions[bot]@users.noreply.github.com" \
  commit -qm "relatórios do CI (run ${GITHUB_RUN_NUMBER:-?}, $nome)"
git push -q -f "https://x-access-token:${GH_TOKEN}@github.com/${GITHUB_REPOSITORY}.git" ci-relatorios \
  || echo "aviso: não publiquei os relatórios"
