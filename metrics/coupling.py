# /// script
# requires-python = ">=3.12"
# dependencies = ["matplotlib==3.9.3"]
# ///
"""Mede o acoplamento de um pacote Python segundo a régua fixa do desafio.

Uso:
    uv run metrics/coupling.py <caminho/para/app/helpdesk> <nome>
    python metrics/coupling.py <caminho/para/app/helpdesk> <nome>   (com matplotlib instalado)

Grava metrics/results/<nome>.csv (component,ca,ce,i,a,d) e metrics/results/<nome>.png
(gráfico A x I com a Main Sequence).

Régua:
- componente: cada módulo .py do pacote, incluindo subpastas, identificado pelo caminho com
  pontos relativo à raiz do pacote (ex.: adapters.gateway); os __init__.py não são componentes;
- dependência: um import, relativo ou absoluto, que resolve para outro componente; bibliotecas
  externas e da biblioteca padrão não contam; cada componente de destino conta uma vez;
- Ca: quantos componentes importam este; Ce: quantos este importa;
- I = Ce / (Ce + Ca), ou 0 quando os dois são zero;
- A = classes abstratas (herdam de typing.Protocol ou abc.ABC) / total de classes, ou 0 sem classes;
- D = |A + I - 1|; valores arredondados para 2 casas.
"""

import ast
import csv
import sys
from pathlib import Path

RESULTS = Path(__file__).parent / "results"
ABSTRACT_BASES = {"Protocol", "typing.Protocol", "ABC", "abc.ABC"}


def components_of(root: Path) -> dict[str, Path]:
    found = {}
    for path in sorted(root.rglob("*.py")):
        if path.name == "__init__.py":
            continue
        name = ".".join(path.relative_to(root).with_suffix("").parts)
        found[name] = path
    return found


def base_name(node: ast.expr) -> str:
    if isinstance(node, ast.Subscript):  # Protocol[T]
        node = node.value
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return f"{base_name(node.value)}.{node.attr}"
    return ""


def dependencies(name: str, tree: ast.Module, root_name: str, known: set[str]) -> set[str]:
    package = name.split(".")[:-1]
    targets: set[str] = set()

    def resolve(parts: list[str], names: list[str]) -> None:
        dotted = ".".join(parts)
        if dotted in known:
            targets.add(dotted)
        for item in names:
            candidate = ".".join(parts + [item])
            if candidate in known:
                targets.add(candidate)

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                parts = alias.name.split(".")
                if parts[0] == root_name:
                    resolve(parts[1:], [])
        elif isinstance(node, ast.ImportFrom):
            module = node.module.split(".") if node.module else []
            if node.level:
                keep = len(package) - (node.level - 1)
                if keep < 0:
                    continue
                parts = package[:keep] + module
            elif module and module[0] == root_name:
                parts = module[1:]
            else:
                continue
            resolve(parts, [alias.name for alias in node.names])

    targets.discard(name)
    return targets


def abstractness(tree: ast.Module) -> float:
    classes = [node for node in ast.walk(tree) if isinstance(node, ast.ClassDef)]
    if not classes:
        return 0.0
    abstract = [c for c in classes if any(base_name(b) in ABSTRACT_BASES for b in c.bases)]
    return len(abstract) / len(classes)


def measure(root: Path) -> list[dict]:
    found = components_of(root)
    trees = {name: ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
             for name, path in found.items()}
    deps = {name: dependencies(name, tree, root.name, set(found)) for name, tree in trees.items()}
    rows = []
    for name in sorted(found):
        ce = len(deps[name])
        ca = sum(1 for other, targets in deps.items() if other != name and name in targets)
        i = ce / (ce + ca) if ce + ca else 0.0
        a = abstractness(trees[name])
        d = abs(a + i - 1)
        rows.append({"component": name, "ca": ca, "ce": ce,
                     "i": round(i, 2), "a": round(a, 2), "d": round(d, 2)})
    return rows


def write_csv(rows: list[dict], target: Path) -> None:
    with target.open("w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file, lineterminator="\n")
        writer.writerow(["component", "ca", "ce", "i", "a", "d"])
        for r in rows:
            writer.writerow([r["component"], r["ca"], r["ce"], f"{r['i']:.2f}", f"{r['a']:.2f}", f"{r['d']:.2f}"])


def plot(rows: list[dict], title: str, target: Path) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(8, 8))
    ax.fill([0, 0.5, 0], [0, 0, 0.5], color="#d9534f", alpha=0.12, label="zona de dor")
    ax.fill([1, 0.5, 1], [1, 1, 0.5], color="#f0ad4e", alpha=0.12, label="zona de inutilidade")
    ax.plot([0, 1], [1, 0], color="#2c7be5", linewidth=1.5, label="Main Sequence (A + I = 1)")
    ax.scatter([r["i"] for r in rows], [r["a"] for r in rows], color="#222", zorder=3)
    placed: list[tuple[float, float]] = []
    for r in sorted(rows, key=lambda r: (r["i"], r["a"])):
        # Rótulos de pontos próximos descem em cascata para não se sobreporem.
        offset = sum(1 for (i, a) in placed if abs(i - r["i"]) < 0.2 and abs(a - r["a"]) < 0.04)
        placed.append((r["i"], r["a"]))
        ax.annotate(f"{r['component']} (D={r['d']:.2f})", (r["i"], r["a"]),
                    xytext=(6, 6 - 12 * offset), textcoords="offset points", fontsize=8)
    ax.set_xlim(-0.05, 1.05)
    ax.set_ylim(-0.05, 1.05)
    ax.set_xlabel("I (instabilidade) = Ce / (Ce + Ca)")
    ax.set_ylabel("A (abstração)")
    ax.set_title(f"Main Sequence: {title}")
    ax.grid(alpha=0.3)
    ax.legend(loc="upper right", fontsize=8)
    fig.tight_layout()
    fig.savefig(target, dpi=120)
    plt.close(fig)


def main() -> None:
    if len(sys.argv) != 3:
        sys.exit("uso: coupling.py <caminho/para/app/helpdesk> <nome>")
    root = Path(sys.argv[1]).resolve()
    name = sys.argv[2]
    if not root.is_dir():
        sys.exit(f"pasta não encontrada: {root}")
    rows = measure(root)
    RESULTS.mkdir(parents=True, exist_ok=True)
    write_csv(rows, RESULTS / f"{name}.csv")
    plot(rows, name, RESULTS / f"{name}.png")
    print(f"{'component':<28}{'ca':>4}{'ce':>4}{'i':>6}{'a':>6}{'d':>6}")
    for r in rows:
        print(f"{r['component']:<28}{r['ca']:>4}{r['ce']:>4}{r['i']:>6.2f}{r['a']:>6.2f}{r['d']:>6.2f}")
    print(f"\ngravado: {RESULTS / (name + '.csv')} e {RESULTS / (name + '.png')}")


if __name__ == "__main__":
    main()
