"""The linkage notebook labels through the library, not by hand."""

import re
from pathlib import Path

import omnisus as sus

LINKAGE = Path(__file__).resolve().parents[3] / "notebooks" / "linkage.py"


def test_linkage_labels_er_errors_with_odb_label():
    """The ER dictionary labels `co_erro` (MOTERRO.dbf); the notebook shows it."""
    texto = LINKAGE.read_text(encoding="utf-8")
    assert "não rotula `co_erro`" not in texto
    assert 'columns=["co_erro"]' in texto


def _rodar(monkeypatch, tmp_path, fonte, servidos, lake=None):
    """Run the notebook text ``fonte`` with EXECUTAR on, the server listing only
    ``servidos`` (dataset -> {scope: bytes}). With ``servidos=None`` the server is out:
    any listing or download fails the test. ``lake`` is the notebook's ``--lake``.
    Returns the outputs as plain text, the defs and the downloaded paths."""
    import importlib.util
    import sys

    from tests.support import fake_datasus

    runner = sys.modules["omnisus.sources.datasus_ftp._runner"]
    baixados = []
    if servidos is None:

        def listagem(d, **_kw):
            raise AssertionError(f"the notebook asked the server for {getattr(d, 'name', d)}")

        async def baixar(entrada, **_kw):
            raise AssertionError(f"the notebook downloaded {entrada.path}")

        monkeypatch.setattr(runner, "fetch_dbc_bytes", baixar)
    else:
        baixados = fake_datasus.serve_many(
            monkeypatch, [(base, arquivos, "final") for base, arquivos in servidos.items()]
        )
        listar = runner.list_sources

        def listagem(d, **kw):
            d = sus.resolve(d) if isinstance(d, str) else d
            return listar(d, **kw) if d.name in servidos else {}

    for alvo in (
        "omnisus.sources.datasus_ftp._runner.list_sources",
        "omnisus.sources.datasus_ftp.inventory.list_sources",
        "omnisus.list_sources",
    ):
        monkeypatch.setattr(alvo, listagem)
    monkeypatch.setenv("OMNISUS_DATA_DIR", str(tmp_path / "lake"))
    monkeypatch.delenv("OMNISUS_LINKAGE_LAKE", raising=False)
    monkeypatch.chdir(tmp_path)
    argumentos = ["linkage.py", "--executar", "true"]
    monkeypatch.setattr(sys, "argv", argumentos + (["--lake", lake] if lake else []))
    caminho = tmp_path / "linkage.py"
    caminho.write_text(fonte, encoding="utf-8")
    spec = importlib.util.spec_from_file_location("notebook_linkage", caminho)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    outputs, defs = module.app.run()
    html = " ".join(str(getattr(o, "text", o)) for o in outputs if o is not None)
    return re.sub(r"<[^>]+>", "", html), defs, baixados


def test_linkage_names_the_required_bases_it_cannot_find(monkeypatch, tmp_path, dbc_fixture):
    """Only SIM RR 2022 is listed (the real DORR2022.dbc excerpt): SINASC and SIH RD are
    missing, so the notebook says it needs them and stops, before downloading anything,
    instead of a KeyError (#44)."""
    from omnisus.sources._base import ScopeKey

    sim = {ScopeKey(uf="RR", ano=2022): dbc_fixture("sim_rr_2022_mini").read_bytes()}
    texto, defs, baixados = _rodar(
        monkeypatch, tmp_path, LINKAGE.read_text(encoding="utf-8"), {"sim_obitos": sim}
    )

    assert "Faltam: sinasc_nascidos_vivos, sih_aih_reduzida." in texto
    assert "verificacoes" not in defs
    assert baixados == []


def test_linkage_refuses_to_skip_a_required_base(monkeypatch, tmp_path, dbc_fixture):
    """SIM, SINASC and SIH RD are all listed, but SINASC is in PULAR: the notebook names
    it and stops before any download (#44). The SIH listing reuses the real RD RR 2024-01
    excerpt as RR 2022-01; it is listed, never downloaded."""
    from omnisus.sources._base import ScopeKey

    fonte = LINKAGE.read_text(encoding="utf-8")
    assert fonte.count("    PULAR = set()\n") == 1
    fonte = fonte.replace("    PULAR = set()\n", '    PULAR = {"sinasc_nascidos_vivos"}\n')
    servidos = {
        "sim_obitos": {ScopeKey(uf="RR", ano=2022): dbc_fixture("sim_rr_2022_mini").read_bytes()},
        "sinasc_nascidos_vivos": {
            ScopeKey(uf="RR", ano=2022): dbc_fixture("sinasc_rr_2022_mini").read_bytes()
        },
        "sih_aih_reduzida": {
            ScopeKey(uf="RR", ano=2022, mes=1): dbc_fixture("sih_rr_2024_01_mini").read_bytes()
        },
    }
    texto, defs, baixados = _rodar(monkeypatch, tmp_path, fonte, servidos)

    assert "Faltam: sinasc_nascidos_vivos." in texto
    assert "verificacoes" not in defs
    assert baixados == []


def test_linkage_names_the_required_bases_missing_from_the_lake(
    monkeypatch, tmp_path, dbc_fixture
):
    """#361: with ``--lake``, the notebook looks for its bases in that lake, without the
    server, and says "no lake": the lake has SIM RR 2022 (DORR2022.dbc) and nothing else."""
    from tests.support import fake_datasus

    from omnisus.sources._base import ScopeKey

    alvo = f"ducklake:{tmp_path / 'carregado' / 'omnisus.ducklake'}"
    sim = {ScopeKey(uf="RR", ano=2022): dbc_fixture("sim_rr_2022_mini").read_bytes()}
    fake_datasus.serve(monkeypatch, "sim_obitos", sim)
    sus.load("sim_obitos", years=[2022], ufs=["RR"], target=alvo)

    texto, defs, _ = _rodar(
        monkeypatch, tmp_path, LINKAGE.read_text(encoding="utf-8"), None, lake=alvo
    )

    assert "Faltam no lake: sinasc_nascidos_vivos, sih_aih_reduzida." in texto
    assert "verificacoes" not in defs


def test_linkage_finds_the_same_pairs_from_the_server_and_from_the_lake(
    monkeypatch, tmp_path, dbc_fixture
):
    """#361: the whole notebook runs on real files of RR 2022 that link: SIM (DORR2022),
    SINASC (DNRR2022), SIH RD (RDRR2212) and BPA-I (BIRR2201). The first run downloads them;
    the second reads the lake the first one wrote, with the server out, writes nothing in
    it, and every pass of the cascades finds the same pairs."""
    from omnisus.sources._base import ScopeKey

    ano = ScopeKey(uf="RR", ano=2022)
    servidos = {
        "sim_obitos": {ano: dbc_fixture("sim_rr_2022_mini").read_bytes()},
        "sinasc_nascidos_vivos": {ano: dbc_fixture("sinasc_rr_2022_mini").read_bytes()},
        "sih_aih_reduzida": {
            ScopeKey(uf="RR", ano=2022, mes=12): dbc_fixture("sih_rd_rr_2022_12_mini").read_bytes()
        },
        "sia_bpa_individualizado": {
            ScopeKey(uf="RR", ano=2022, mes=1): dbc_fixture("sia_bi_rr_2022_01_mini").read_bytes()
        },
    }
    fonte = LINKAGE.read_text(encoding="utf-8")
    com_servidor, sem_servidor = tmp_path / "com_servidor", tmp_path / "sem_servidor"
    com_servidor.mkdir()
    sem_servidor.mkdir()

    _, baixou, baixados = _rodar(monkeypatch, com_servidor, fonte, servidos)
    assert len(baixados) == 4

    lake = f"ducklake:{com_servidor / 'lake' / 'omnisus.ducklake'}"
    with sus.LakeReader(lake) as leitor:
        antes = leitor.snapshots()
    _, leu, _ = _rodar(monkeypatch, sem_servidor, fonte, None, lake=lake)
    assert not (sem_servidor / "lake").exists()
    with sus.LakeReader(lake) as leitor:
        assert leitor.snapshots() == antes, "the notebook wrote in the lake it was given"

    for passos in ("passos_sih_sim", "passos_sim_nv", "passos_nv_sih", "passos_sim_sia"):
        assert leu[passos].equals(baixou[passos]), passos
    for resumo in ("resumo_sih_sim", "resumo_sim_nv", "resumo_nv_sih", "resumo_sim_sia"):
        assert leu[resumo] == baixou[resumo], resumo
    # Without pairs the comparison would prove nothing. SIM -> SINASC uses the two whole
    # files, so its passes are those of evidence/2026-09-23-colunas-e-linkage.md.
    assert leu["passos_sim_nv"]["pares"].to_list()[:2] == [117, 23]
    assert leu["passos_sih_sim"]["pares"].sum() > 0
    assert leu["passos_nv_sih"]["pares"].sum() > 0
    # The key holds the sex: without a map for the BPA-I's `sexopac`, no pair is possible.
    assert leu["passos_sim_sia"]["pares"].sum() > 0


def _resumo_de(contagens, validacao=95.0):
    """The notebook's ``resumo`` on a cascade given as ``(pares, pares no controle)`` per
    pass. The input is a pass report (counts), not DATASUS bytes: what is under test is
    the verdict rule of CONTEXT.md ("Viable linkage")."""
    import importlib.util

    import polars as pl

    spec = importlib.util.spec_from_file_location("notebook_linkage_regra", LINKAGE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    _, defs = module.ferramentas_de_linkage.run(pl=pl)
    passos = pl.DataFrame(
        [
            {"passo": n, "chaves": "k", "pares": reais, "pares no controle negativo": controle}
            for n, (reais, controle) in enumerate(contagens, start=1)
        ]
    ).with_columns(
        (100 * pl.col("pares no controle negativo") / pl.col("pares"))
        .round(1)
        .alias("% estimado por acaso")
    )
    pares = pl.DataFrame(
        {"passo": [n for n, (reais, _) in enumerate(contagens, start=1) for _ in range(reais)]},
        schema={"passo": pl.Int32},
    )
    a = pl.DataFrame({"id": range(2 * pares.height)})
    return defs["resumo"]("teste", a, pares, passos, "validação", validacao)


def test_veredito_decide_passo_a_passo():
    """#88: CONTEXT.md, "Every kept pass has at most 5% estimated chance". A pass at 10%
    makes the linkage "com cautela" even when the summed chance is 1.8%."""
    linha = _resumo_de([(1000, 10), (100, 10)])
    assert linha["% estimado por acaso"] == 10.0
    assert linha["veredito"] == "com cautela"
    assert _resumo_de([(1000, 10), (100, 5)])["veredito"] == "viável"


def test_passo_acima_de_20_por_cento_torna_o_linkage_nao_viavel():
    """#88: CONTEXT.md, "Above 20% chance, or when a pass's control finds as many pairs
    as the pass itself, it is 'not viable'": the pass is not dropped and the linkage
    does not go on."""
    acima = _resumo_de([(1000, 0), (50, 20)])
    assert acima["pares"] == 1050
    assert acima["passos reprovados"] == "2"
    assert acima["veredito"] == "não viável"
    assert _resumo_de([(1000, 0), (5, 5)])["veredito"] == "não viável"
