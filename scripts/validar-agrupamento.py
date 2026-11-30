"""Compara K na base geral da CVM, com a triagem usada no ATLAS SAD.

uv run --no-project --python 3.12 --with scikit-learn==1.7.2 \
  --with numpy==2.2.6 python scripts/validar-agrupamento.py
"""

import hashlib
import json
import subprocess
from pathlib import Path

import numpy as np
import sklearn
from sklearn.cluster import KMeans
from sklearn.metrics import adjusted_rand_score, pairwise_distances, silhouette_samples
from sklearn.preprocessing import StandardScaler
from threadpoolctl import threadpool_limits

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "public" / "base-cvm-2026-b3.json"
SEMENTES = 40
SUBAMOSTRAS = 50
FRACAO = 0.8
INICIOS_REFERENCIA = 20


def perfis_do_aplicativo() -> dict:
    codigo = """
      import { criarBenchmarkPadrao } from './src/lib/default-benchmark.ts';
      import { pontosAmostra } from './src/lib/market-clusters.ts';
      const base = criarBenchmarkPadrao();
      console.log(JSON.stringify({
        atipicos: base.casosAtipicos,
        perfis: Object.fromEntries(pontosAmostra(base).map(p => [p.empresa, p.perfil])),
      }));
    """
    return json.loads(
        subprocess.check_output(["node", "--input-type=module", "-e", codigo], cwd=ROOT)
    )


def resumir_particao(rotulos: np.ndarray, distancias: np.ndarray) -> dict:
    silhuetas = silhouette_samples(distancias, rotulos, metric="precomputed")
    return {
        "silhuetaMedia": float(silhuetas.mean()),
        "grupos": [
            {"empresas": int(membros.sum()), "silhuetaMedia": float(silhuetas[membros].mean())}
            for membros in (rotulos == rotulo for rotulo in np.unique(rotulos))
        ],
    }


def resumir_ari(valores: list[float]) -> dict:
    q1, mediana, q3 = np.quantile(valores, [0.25, 0.5, 0.75])
    return {"q1": float(q1), "mediana": float(mediana), "q3": float(q3)}


def comparar(k: int, valores: np.ndarray, dados: np.ndarray, distancias: np.ndarray,
             indices: list[np.ndarray]) -> tuple[dict, np.ndarray]:
    referencia = KMeans(n_clusters=k, n_init=INICIOS_REFERENCIA, random_state=42).fit(dados)
    rotulos = referencia.labels_
    ari_sementes = [
        adjusted_rand_score(rotulos, KMeans(n_clusters=k, n_init=1, random_state=s).fit_predict(dados))
        for s in range(SEMENTES)
    ]
    ari_subamostras = []
    for s, treino in enumerate(indices):
        # Reajustar a escala no subconjunto testa o efeito da redução da amostra de treino.
        escala = StandardScaler().fit(valores[treino])
        modelo = KMeans(n_clusters=k, n_init=INICIOS_REFERENCIA, random_state=s)
        modelo.fit(escala.transform(valores[treino]))
        ari_subamostras.append(adjusted_rand_score(rotulos, modelo.predict(escala.transform(valores))))
    return {
        "k": k,
        **resumir_particao(rotulos, distancias),
        "ariSementes": resumir_ari(ari_sementes),
        "ariSubamostras": resumir_ari(ari_subamostras),
    }, rotulos


def main() -> None:
    bruto = BASE.read_bytes()
    base = json.loads(bruto)
    empresas = base["empresas"]
    valores = np.array([
        [e["patrimonio"], e["receita"], -e["custos"], e["fluxoInvestimentoOriginal"]]
        for e in empresas
    ])
    q1, q3 = np.quantile(valores, [0.25, 0.75], axis=0, method="linear")
    iqr = q3 - q1
    atipicos = ((iqr > 0) & ((valores < q1 - 3 * iqr) | (valores > q3 + 3 * iqr))).any(axis=1)
    app = perfis_do_aplicativo()
    nomes = [e["empresa"].strip() for e in empresas]
    assert {n for n, atipico in zip(nomes, atipicos, strict=True) if atipico} == set(app["atipicos"])

    pares = valores[~atipicos]
    dados = StandardScaler().fit_transform(pares)
    distancias = pairwise_distances(dados, metric="euclidean")
    np.fill_diagonal(distancias, 0)
    rng = np.random.default_rng(42)
    indices = [
        np.sort(rng.choice(len(pares), size=int(FRACAO * len(pares)), replace=False))
        for _ in range(SUBAMOSTRAS)
    ]
    with threadpool_limits(limits=1):
        comparacoes = [comparar(k, pares, dados, distancias, indices) for k in range(3, 8)]
    rotulos_app = np.array([
        app["perfis"][n] for n, atipico in zip(nomes, atipicos, strict=True) if not atipico
    ])
    print(json.dumps({
        "base": BASE.name,
        "sha256Base": hashlib.sha256(bruto).hexdigest(),
        "dataReferencia": base["dataReferencia"],
        "empresasBase": len(empresas),
        "casosAtipicos": int(atipicos.sum()),
        "paresTreinoCompleto": len(pares),
        "numpy": np.__version__,
        "scikitLearn": sklearn.__version__,
        "inicializacoesReferencia": INICIOS_REFERENCIA,
        "testesSementes": SEMENTES,
        "testesSubamostras": SUBAMOSTRAS,
        "fracaoSubamostra": FRACAO,
        "configuracaoAtual": {
            **resumir_particao(rotulos_app, distancias),
            "ariContraReferenciaK3": adjusted_rand_score(rotulos_app, comparacoes[0][1]),
        },
        "comparacoes": [resultado for resultado, _ in comparacoes],
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
