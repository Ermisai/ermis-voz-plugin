"""Ponta a ponta do cliente contra um servidor de pé: daemon com áudio de arquivo (e eco), MCP por stdio e o hook Stop.

    VOZ_SERVIDOR=https://voice-api.live.ermis.ai VOZ_TOKEN=SUA_CHAVE uv run python tests/e2e.py   (em cliente/)

Usa a Voice API de verdade (gasta uns minutos de créditos da conta da chave).
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "servidor" / "tests" / "data"
HOME = Path(tempfile.mkdtemp(prefix="ermis-voz-e2e-"))
os.environ["ERMIS_VOZ_HOME"] = str(HOME)
os.environ.setdefault("VOZ_SERVIDOR", "https://voice-api.live.ermis.ai")

from ermis_voz.config import set_modo  # noqa: E402
from ermis_voz.daemon import pedir, rodando  # noqa: E402
from ermis_voz.formato import resultado_conversar  # noqa: E402

LONGA = ("Rodei os testes e três falharam no arquivo de cliente. O primeiro é um erro de importação, o segundo um "
         "tempo esgotado e o terceiro uma comparação de texto. Quer que eu mostre o primeiro erro?")
ok = True


def check(name: str, cond: bool, extra: str = "") -> None:
    global ok
    ok &= bool(cond)
    print(f"   [{'ok' if cond else 'FALHOU'}] {name}" + (f"  ({extra})" if extra else ""))


async def dizer_depois(segundos: float, wav: str) -> None:
    await asyncio.sleep(segundos)
    await pedir({"cmd": "teste_dizer", "wav": str(DATA / wav)})


def mcp_chamar(tools: list[tuple[str, dict]]) -> list[dict]:
    """JSON-RPC cru pelo stdio do `ermis-voz mcp`."""
    proc = subprocess.Popen([sys.executable, "-m", "ermis_voz.cli", "mcp"], stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, env=os.environ.copy())

    def send(obj):
        proc.stdin.write(json.dumps(obj) + "\n")
        proc.stdin.flush()

    def recv(rid):
        while True:
            line = proc.stdout.readline()
            if not line:
                raise RuntimeError("mcp fechou")
            msg = json.loads(line)
            if msg.get("id") == rid:
                return msg

    send({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
        "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "e2e", "version": "0"}}})
    recv(1)
    send({"jsonrpc": "2.0", "method": "notifications/initialized"})
    send({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    out = [recv(2)]
    for i, (name, args) in enumerate(tools, start=3):
        send({"jsonrpc": "2.0", "id": i, "method": "tools/call", "params": {"name": name, "arguments": args}})
        out.append(recv(i))
    proc.terminate()
    return out


async def main() -> int:
    (HOME / "config.json").write_text(json.dumps({"servidor": os.environ["VOZ_SERVIDOR"], "token": os.environ["VOZ_TOKEN"]}))
    log = open(HOME / "daemon.log", "w")
    # o daemon lê o servidor e o token do config.json (como no notebook): VOZ_* no ambiente teria prioridade sobre ele
    env_daemon = {k: v for k, v in os.environ.items() if k not in ("VOZ_SERVIDOR", "VOZ_TOKEN")}
    daemon = subprocess.Popen([sys.executable, "-m", "ermis_voz.cli", "daemon", "--arquivo", "--eco-db", "-14",
                               "--gravar-saida", str(HOME / "alto-falante.wav")], cwd=ROOT, stdout=log, stderr=log,
                              env=env_daemon)
    try:
        for _ in range(100):
            if rodando():
                break
            await asyncio.sleep(0.1)
        for _ in range(300):  # a primeira sessão pode levar uns segundos (e uma segunda tentativa)
            st = await pedir({"cmd": "status"})
            if st.get("conectado"):
                break
            await asyncio.sleep(0.1)
        check("daemon conectado", st.get("conectado"), st.get("sessao") or st.get("erro", ""))
        await asyncio.sleep(2)  # a Voice API perde a fala dita no primeiro segundo da sessão (05/11)

        print("a) a pessoa fala uma frase técnica")
        await pedir({"cmd": "teste_dizer", "wav": str(DATA / "tecnica.wav")})
        res = await pedir({"cmd": "ouvir", "timeout": 15})
        fala = res.get("fala") or {}
        check("fala ouvida", "pytest" in (fala.get("texto") or "").lower(), fala.get("texto", ""))
        estado = json.loads((HOME / "estado.json").read_text())
        check("estado: Claude pensando", estado["estado"] == "claude_pensando", estado["estado"])

        print("a2) o Claude demora: frase de espera")
        await asyncio.sleep(2.5)
        st = await pedir({"cmd": "status"})
        check("frase de espera tocou", st.get("esperas_faladas") == 1, str(st.get("esperas_faladas")))

        print("b) o agente fala e só o eco volta")
        t0 = time.monotonic()
        res = await pedir({"cmd": "conversar", "texto": LONGA, "esperar_resposta": True, "timeout": 4})
        check("sem interrupção", not res.get("interrompido"))
        check("silêncio depois", res.get("fala") is None, f"{time.monotonic() - t0:.1f} s")

        print("c) a pessoa interrompe por cima do eco")
        task = asyncio.create_task(dizer_depois(2.0, "pessoa.wav"))
        res = await pedir({"cmd": "conversar", "texto": LONGA, "esperar_resposta": True, "timeout": 15})
        await task
        check("interrompido", bool(res.get("interrompido")))
        check("a fala dela", "primeiro" in ((res.get("fala") or {}).get("texto") or ""), (res.get("fala") or {}).get("texto", ""))
        print("   para o Claude:\n      " + resultado_conversar(res).replace("\n", "\n      "))

        print("d) MCP por stdio")
        out = mcp_chamar([("voz_status", {}), ("falar", {"mensagem": "Teste do MCP."})])
        nomes = sorted(t["name"] for t in out[0]["result"]["tools"])
        check("ferramentas", nomes == ["conversar", "falar", "ouvir", "voz_status"], ", ".join(nomes))
        texto = out[1]["result"]["content"][0]["text"]
        check("voz_status", "conectado: True" in texto)
        check("falar", "[ok]" in out[2]["result"]["content"][0]["text"])
        await asyncio.sleep(3)

        print("e) hook Stop no modo mãos livres")
        set_modo("maos_livres")
        tr = HOME / "transcricao.jsonl"
        tr.write_text(json.dumps({"type": "assistant", "message": {"content": [
            {"type": "text", "text": "Achei o erro: falta um import no cliente.py. Quer que eu corrija?\n\n```\nx\n```"}]}}))
        hook = await asyncio.create_subprocess_exec(sys.executable, "-m", "ermis_voz.cli", "hook", "stop",
                                                    stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                                                    env=os.environ.copy())
        task = asyncio.create_task(dizer_depois(6.0, "pessoa.wav"))
        stdout, _ = await asyncio.wait_for(hook.communicate(json.dumps({"transcript_path": str(tr)}).encode()), 60)
        await task
        saida = json.loads(stdout or b"{}")
        check("decision block", saida.get("decision") == "block")
        check("com a fala dela", "primeiro" in saida.get("reason", ""), saida.get("reason", "")[:120].replace("\n", " | "))
        set_modo("ferramenta")

        print("f) hook PostToolUse com fala pendente")
        await pedir({"cmd": "teste_dizer", "wav": str(DATA / "tecnica.wav")})
        await asyncio.sleep(7)
        hook = subprocess.run([sys.executable, "-m", "ermis_voz.cli", "hook", "post-tool-use"], input="{}",
                              capture_output=True, text=True, env=os.environ.copy(), timeout=20)
        ctx = json.loads(hook.stdout or "{}").get("hookSpecificOutput", {}).get("additionalContext", "")
        check("contexto com a fala", "pytest" in ctx.lower(), ctx[:100].replace("\n", " | "))

        print('g) modo comando: só "Ermis, ..." vira pedido')
        set_modo("comando")
        await asyncio.sleep(2.5)  # o daemon passa o modo ao servidor no próximo pulso
        estado = lambda: json.loads((HOME / "estado.json").read_text())  # noqa: E731
        await pedir({"cmd": "teste_dizer", "wav": str(DATA / "tecnica.wav")})
        await asyncio.sleep(7)
        check("sem a palavra: ignorada", estado().get("comando") is None)
        await pedir({"cmd": "teste_dizer", "wav": str(DATA / "ermis_0.wav")})
        await asyncio.sleep(7)
        cmd = estado().get("comando") or {}
        check("com a palavra: comando", "testes" in (cmd.get("texto") or "").lower(), cmd.get("texto", ""))
        check("bloco para o Claude", (cmd.get("bloco") or "").startswith("[fala] "), (cmd.get("bloco") or "")[:60])
        primeiro = cmd.get("id")
        await pedir({"cmd": "teste_dizer", "wav": str(DATA / "ermis_3.wav")})  # "Ermis." sozinho
        await asyncio.sleep(5)
        await pedir({"cmd": "teste_dizer", "wav": str(DATA / "pessoa.wav")})
        await asyncio.sleep(7)
        cmd = estado().get("comando") or {}
        check('"Ermis." e depois o pedido', cmd.get("id") != primeiro and "primeiro" in (cmd.get("texto") or ""),
              cmd.get("texto", ""))

        print("h) modo comando: falar por cima não corta (nem com a palavra: a Voice API descarta o que é dito sobre "
              "uma fala sem barge-in)")
        task = asyncio.create_task(dizer_depois(1.5, "pessoa.wav"))
        res = await pedir({"cmd": "falar", "texto": LONGA, "esperar_fim": True}, timeout=60)
        await task
        check("sem a palavra: não cortou", not res.get("interrompido"))
        await asyncio.sleep(3)
        task = asyncio.create_task(dizer_depois(1.5, "ermis_4.wav"))
        res = await pedir({"cmd": "falar", "texto": LONGA, "esperar_fim": True}, timeout=60)
        await task
        check("com a palavra: também não corta", not res.get("interrompido"))
        set_modo("ferramenta")

        print("i) narração do pensamento, lida da transcrição")
        tr = HOME / "sessao.jsonl"
        tr.write_text(json.dumps({"type": "user", "message": {"content": "roda os testes"}}) + "\n")
        await pedir({"cmd": "transcricao", "caminho": str(tr)})
        await asyncio.sleep(1)

        def escreve(blocos, stop="tool_use"):
            with tr.open("a") as f:
                f.write(json.dumps({"type": "assistant", "message": {"id": "m", "stop_reason": stop,
                                                                     "content": blocos}}) + "\n")

        base = (await pedir({"cmd": "status"}))["narracoes"]
        escreve([{"type": "thinking", "thinking": "Vou rodar os testes do cliente e olhar a primeira falha. Depois "
                                                  "comparo com a versão anterior."}])
        await asyncio.sleep(1.5)
        st = await pedir({"cmd": "status"})
        check("pensamento em português: falado", st["narracoes"] == base + 1, str(st["narracoes"] - base))
        escreve([{"type": "thinking", "thinking": "Let me check the test output first and then fix the import."}])
        escreve([{"type": "text", "text": "Pronto, os testes passaram."}], stop="end_turn")
        await asyncio.sleep(6)
        st = await pedir({"cmd": "status"})
        check("inglês e texto final: não", st["narracoes"] == base + 1, str(st["narracoes"] - base))
        escreve([{"type": "text", "text": "Agora vou rodar o pytest no arquivo de sessão para conferir o eco, "
                                          "que é o que mais demora."}])
        await asyncio.sleep(1.5)
        st = await pedir({"cmd": "status"})
        check("narração entre ferramentas: falada", st["narracoes"] == base + 2, str(st["narracoes"] - base))
        res = await pedir({"cmd": "falar", "texto": "Terminei: três testes falharam.", "esperar_fim": True})
        check("a resposta corta a narração e toca", not res.get("interrompido"))

        print("j) palavra-chave personalizada")
        cli = subprocess.run([sys.executable, "-m", "ermis_voz.cli", "palavra", "Jarvis", "--grafias", "jarbas"],
                             capture_output=True, text=True, env=os.environ.copy(), timeout=20)
        st = await pedir({"cmd": "status"})
        check("palavra trocada no daemon", st.get("palavra") == "Jarvis", cli.stdout.splitlines()[0] if cli.stdout else cli.stderr)
        estado_j = json.loads((HOME / "estado.json").read_text())
        check("painel vê a palavra", estado_j.get("palavra") == "Jarvis")

        print("l) uma fala que já vinha antes de o agente começar não o interrompe")
        await pedir({"cmd": "teste_dizer", "wav": str(DATA / "pessoa.wav")})  # ~3,5 s de fala
        await asyncio.sleep(0.8)
        res = await pedir({"cmd": "falar", "texto": "Rodei os testes e três falharam no arquivo de cliente.",
                           "esperar_fim": True}, timeout=60)
        check("não cortou", not res.get("interrompido"))
        await asyncio.sleep(5)

        print("k) modo leitura: microfone mudo; resposta longa lida pela abertura, até 2 minutos")
        set_modo("leitura")
        await asyncio.sleep(2.5)
        antes = (await pedir({"cmd": "status"}))
        await pedir({"cmd": "teste_dizer", "wav": str(DATA / "tecnica.wav")})
        await asyncio.sleep(7)
        depois = (await pedir({"cmd": "status"}))
        check("nada do microfone vira fala", depois["pendentes"] == antes["pendentes"] and
              depois.get("estado") != "pessoa_falando")
        abertura = ("Terminei a revisão: os três serviços responderam e só o detector de eco falhou, por um limiar "
                    "alto demais. Preciso que você decida se eu baixo o limiar agora.")
        longa = abertura + "\n\n" + "\n\n".join(
            f"## Etapa {i}\n\nNa etapa {i} o serviço respondeu e os testes passaram; " + "detalhe técnico " * 30
            for i in range(30))
        tr = HOME / "leitura.jsonl"
        tr.write_text(json.dumps({"type": "assistant", "message": {"stop_reason": "end_turn",
                                                                    "content": [{"type": "text", "text": longa}]}}))
        hook = await asyncio.create_subprocess_exec(sys.executable, "-m", "ermis_voz.cli", "hook", "stop",
                                                    stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                                                    env=os.environ.copy())
        await asyncio.wait_for(hook.communicate(json.dumps({"transcript_path": str(tr)}).encode()), 30)
        await asyncio.sleep(20)  # a abertura (~12 s) mais "os detalhes estão na tela"
        log_txt = (HOME / "daemon.log").read_text()
        linha = [l for l in log_txt.splitlines() if "leitura " in l][-1:]  # noqa: E741
        check("leitura pela abertura", bool(linha) and "abertura" in linha[0], linha[0] if linha else "sem leitura")
        set_modo("ferramenta")

        print("n) modo leitura também narra o pensamento (configurável)")
        set_modo("leitura")
        await asyncio.sleep(2.5)
        trn = HOME / "leitura_pensa.jsonl"
        trn.write_text("")
        await pedir({"cmd": "transcricao", "caminho": str(trn)})
        await asyncio.sleep(1)

        def escreve_n(blocos, stop="tool_use"):
            with trn.open("a") as f:
                f.write(json.dumps({"type": "assistant", "message": {"id": "n", "stop_reason": stop,
                                                                     "content": blocos}}) + "\n")

        base = (await pedir({"cmd": "status"}))["narracoes"]
        escreve_n([{"type": "text", "text": "Vou rodar a bateria de capacidade de novo com oito máquinas virtuais."}])
        await asyncio.sleep(1.5)
        st = await pedir({"cmd": "status"})
        check("leitura: narração falada", st["narracoes"] == base + 1,
              f'{st["narracoes"] - base} {({k: st.get(k) for k in ("estado", "pessoa_falando", "falando", "fila", "modo")})}')
        subprocess.run([sys.executable, "-m", "ermis_voz.cli", "pensamento", "leitura-off"], capture_output=True,
                       env=os.environ.copy(), timeout=20)
        await asyncio.sleep(6)
        escreve_n([{"type": "thinking", "thinking": "Agora vou olhar o relatório gerado e comparar com o anterior."}])
        await asyncio.sleep(1.5)
        st = await pedir({"cmd": "status"})
        check("leitura-off: não narra", st["narracoes"] == base + 1, str(st["narracoes"] - base))
        subprocess.run([sys.executable, "-m", "ermis_voz.cli", "pensamento", "leitura-on"], capture_output=True,
                       env=os.environ.copy(), timeout=20)
        await asyncio.sleep(6)
        escreve_n([{"type": "text", "text": "Vou abrir o arquivo de resultados e conferir a última fase da bateria."}])
        await asyncio.sleep(0.8)
        res = await pedir({"cmd": "ler", "texto": "Pronto: a fase de oito máquinas terminou e ficou dentro do esperado."})
        await asyncio.sleep(8)
        check("leitura-on: narra de novo", (await pedir({"cmd": "status"}))["narracoes"] == base + 2)
        check("a resposta lida corta a narração", res.get("ok"))
        set_modo("ferramenta")

        print("o) config muda o servidor na hora: desconecta e reconecta sozinho")
        certo = os.environ["VOZ_SERVIDOR"]
        cfg_env = {k: v for k, v in os.environ.items() if k not in ("VOZ_SERVIDOR", "VOZ_TOKEN")}
        subprocess.run([sys.executable, "-m", "ermis_voz.cli", "config", "--servidor", "https://127.0.0.1:9"],
                       capture_output=True, env=cfg_env, timeout=20)
        await asyncio.sleep(3)
        st = await pedir({"cmd": "status"})
        check("servidor errado: desconectado", not st.get("conectado"))
        subprocess.run([sys.executable, "-m", "ermis_voz.cli", "config", "--servidor", certo],
                       capture_output=True, env=cfg_env, timeout=20)
        for _ in range(40):
            st = await pedir({"cmd": "status"})
            if st.get("conectado"):
                break
            await asyncio.sleep(0.5)
        check("servidor certo: reconectou sem reiniciar", st.get("conectado"))

        print("m) transcrição ao vivo só com uma janela em uso")
        st = await pedir({"cmd": "status"})
        (HOME / "ativa.json").write_text(json.dumps({"sessao": "s1", "t": time.time() * 1000, "cwd": "/x"}))
        await asyncio.sleep(2.5)
        await pedir({"cmd": "teste_dizer", "wav": str(DATA / "tecnica.wav")})
        await asyncio.sleep(1.5)
        e1 = json.loads((HOME / "estado.json").read_text())
        check("com janela em uso: parcial ao vivo", bool(e1.get("parcial")), e1.get("parcial", "")[:40])
        await pedir({"cmd": "ouvir", "timeout": 10})
    finally:
        try:
            await pedir({"cmd": "sair"}, timeout=5)
        except Exception:  # noqa: BLE001
            pass
        await asyncio.sleep(1)
        daemon.terminate()
    print("OK" if ok else "FALHOU", "— log em", HOME)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
