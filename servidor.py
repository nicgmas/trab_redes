"""
========================================================================
 SERVIDOR - Jogo de Desenho e Adivinhação em Rede (estilo Pictionary)
========================================================================
Disciplina: Redes de Computadores
Trabalho: Interface de Programação de Rede (Sockets) - Cliente/Servidor
Linguagem: Python 3 (biblioteca padrão: socket, threading, json)

RESUMO DO FUNCIONAMENTO:
- O servidor abre um socket TCP e aceita várias conexões simultâneas,
  atendendo cada cliente em uma thread separada (multithreading).
- Um jogador por vez é sorteado para "desenhar" uma palavra secreta.
- Os traços que ele desenha no Canvas são enviados ao servidor e
  retransmitidos (broadcast) em tempo real para os demais clientes.
- Os outros jogadores tentam adivinhar a palavra pelo chat; quem acerta
  primeiro ganha pontos, e o desenhista também pontua.
- Depois de cada rodada (por acerto ou por tempo esgotado), o servidor
  sorteia a próxima palavra e passa a vez para o próximo jogador.

------------------------------------------------------------------------
>>> INOVAÇÃO DO GRUPO EM RELAÇÃO AO PROGRAMA-BASE PESQUISADO <<<
O material de referência pesquisado (ver PDF de apresentação, seção de
Referências) mostrava apenas um EXEMPLO BÁSICO de chat texto cliente/
servidor com sockets. A partir desse conceito, o grupo desenvolveu:

  1) Protocolo de aplicação próprio, estruturado em JSON (e não texto
     puro), permitindo trafegar múltiplos tipos de evento no mesmo
     socket (desenho, chat, sistema, placar, controle de turno).
  2) Transmissão de coordenadas de desenho em tempo real, transformando
     o chat em uma ferramenta colaborativa de desenho compartilhado.
  3) Lógica de turnos com rodízio automático entre os jogadores
     conectados (função start_next_round).
  4) Sistema de pontuação e verificação de palpite no lado do SERVIDOR
     (nunca no cliente, para não permitir "trapaça").
  5) Temporizador de rodada com threading.Timer, encerrando a rodada
     automaticamente se ninguém acertar a tempo.

Todos os trechos abaixo que representam essas adições estão sinalizados
com o comentário "MODIFICAÇÃO DO GRUPO".
------------------------------------------------------------------------
"""

import socket
import threading
import json
import random

# ------------------------- CONFIGURAÇÕES BÁSICAS -------------------------
HOST = '0.0.0.0'   # escuta em todas as interfaces de rede da máquina
PORT = 5555         # porta TCP utilizada pela aplicação

# MODIFICAÇÃO DO GRUPO: banco de palavras sorteadas a cada rodada
PALAVRAS = [
    "gato", "cachorro", "elefante", "bicicleta", "computador",
    "guardachuva", "foguete", "pizza", "violao", "montanha",
    "girassol", "borboleta", "castelo", "sorvete", "telefone",
    "arvore", "aviao", "livro", "chapeu", "estrela"
]

ROUND_TIME = 60  # segundos de duração de cada rodada

# ------------------------- ESTADO GLOBAL DO JOGO -------------------------
clients_lock = threading.Lock()   # protege as estruturas compartilhadas
clients = {}          # socket -> {"name": str, "score": int}
turn_order = []        # ordem de rodízio dos jogadores (lista de sockets)
current_drawer = None  # socket do jogador que está desenhando agora
current_word = None    # palavra secreta da rodada atual
round_timer = None     # threading.Timer da rodada em andamento
game_started = False   # indica se já existe uma partida em andamento


# ------------------------- FUNÇÕES DE COMUNICAÇÃO -------------------------
def send_json(conn, obj):
    """Envia um dicionário Python como uma linha JSON terminada por \\n.
    Usamos \\n como delimitador de mensagens porque o TCP trabalha como
    um fluxo contínuo de bytes (stream), sem separar mensagens sozinho."""
    try:
        data = (json.dumps(obj) + "\n").encode("utf-8")
        conn.sendall(data)
    except Exception:
        pass  # cliente pode ter desconectado nesse meio-tempo


def broadcast(obj, exclude=None):
    """Envia a mesma mensagem para todos os clientes conectados,
    exceto (opcionalmente) para um socket específico."""
    with clients_lock:
        destinos = list(clients.keys())
    for c in destinos:
        if c is exclude:
            continue
        send_json(c, obj)


def broadcast_scoreboard():
    with clients_lock:
        scores = {info["name"]: info["score"] for info in clients.values()}
    broadcast({"type": "scoreboard", "scores": scores})


# ------------------- MODIFICAÇÃO DO GRUPO: LÓGICA DE TURNOS -------------------
def start_next_round():
    """Escolhe o próximo desenhista (rodízio) e sorteia uma nova palavra.
    Também dispara um temporizador que encerra a rodada automaticamente
    caso ninguém acerte a palavra dentro do tempo limite."""
    global current_drawer, current_word, round_timer, game_started, turn_order

    with clients_lock:
        active = list(clients.keys())

    if len(active) < 2:
        game_started = False
        broadcast({"type": "system", "text": "Aguardando mais jogadores para iniciar a partida..."})
        return

    game_started = True

    # atualiza a fila de rodízio caso alguém tenha entrado/saído da sala
    turn_order = [c for c in turn_order if c in active]
    for c in active:
        if c not in turn_order:
            turn_order.append(c)

    if current_drawer in turn_order:
        idx = (turn_order.index(current_drawer) + 1) % len(turn_order)
    else:
        idx = 0

    current_drawer = turn_order[idx]
    current_word = random.choice(PALAVRAS)

    with clients_lock:
        drawer_name = clients[current_drawer]["name"]

    broadcast({"type": "clear"})  # limpa o quadro de todos para a nova rodada
    broadcast({
        "type": "turn_started",
        "drawer": drawer_name,
        "hint": "_" * len(current_word)  # dica: só o tamanho da palavra
    })
    # a palavra secreta só é revelada ao desenhista, em uma mensagem individual
    send_json(current_drawer, {"type": "your_turn", "word": current_word})
    broadcast({
        "type": "system",
        "text": f"{drawer_name} está desenhando agora! Palavra com {len(current_word)} letras."
    })

    if round_timer:
        round_timer.cancel()
    round_timer = threading.Timer(ROUND_TIME, end_round_by_timeout)
    round_timer.daemon = True
    round_timer.start()


def end_round_by_timeout():
    """Chamada automaticamente pelo threading.Timer quando o tempo acaba."""
    broadcast({"type": "system", "text": f"Tempo esgotado! A palavra era: {current_word}"})
    start_next_round()


def handle_correct_guess(guesser_conn, guesser_name):
    """MODIFICAÇÃO DO GRUPO: pontuação. Quem acerta ganha 10 pontos e o
    desenhista ganha 5 pontos de bônus por ter feito um bom desenho."""
    global round_timer
    with clients_lock:
        clients[guesser_conn]["score"] += 10
        if current_drawer in clients:
            clients[current_drawer]["score"] += 5

    broadcast({"type": "system", "text": f"{guesser_name} acertou! A palavra era: {current_word}"})
    broadcast_scoreboard()

    if round_timer:
        round_timer.cancel()

    # pequena pausa de 3s antes de iniciar a próxima rodada
    threading.Timer(3, start_next_round).start()


# ------------------------- THREAD DE ATENDIMENTO POR CLIENTE -------------------------
def handle_client(conn, addr):
    """Cada cliente conectado é atendido em uma thread própria.
    Isso permite que o servidor converse com vários clientes ao mesmo
    tempo sem que um bloqueie o atendimento do outro."""
    buffer = ""
    try:
        while True:
            chunk = conn.recv(4096)
            if not chunk:
                break  # cliente fechou a conexão
            buffer += chunk.decode("utf-8")

            # um recv() pode trazer mais de uma mensagem (ou uma mensagem
            # incompleta); por isso separamos por linha (\n)
            while "\n" in buffer:
                line, buffer = buffer.split("\n", 1)
                if not line.strip():
                    continue
                msg = json.loads(line)
                mtype = msg.get("type")

                if mtype == "join":
                    name = msg.get("name") or f"Jogador{addr[1]}"
                    with clients_lock:
                        clients[conn] = {"name": name, "score": 0}
                    broadcast({"type": "system", "text": f"{name} entrou na sala."})
                    broadcast_scoreboard()
                    if not game_started:
                        start_next_round()

                elif mtype == "draw":
                    # MODIFICAÇÃO DO GRUPO: só o desenhista da vez pode
                    # transmitir traços -> impede trapaça de outro jogador
                    if conn == current_drawer:
                        broadcast(msg, exclude=conn)

                elif mtype == "clear":
                    if conn == current_drawer:
                        broadcast({"type": "clear"})

                elif mtype == "guess":
                    text = msg.get("text", "")
                    with clients_lock:
                        guesser_name = clients[conn]["name"]

                    if conn == current_drawer:
                        # o próprio desenhista só usa o campo como bate-papo
                        broadcast({"type": "chat", "name": guesser_name, "text": text})
                        continue

                    # MODIFICAÇÃO DO GRUPO: verificação do palpite no servidor
                    if current_word and text.strip().lower() == current_word.lower():
                        handle_correct_guess(conn, guesser_name)
                    else:
                        broadcast({"type": "chat", "name": guesser_name, "text": text})

    except (ConnectionResetError, json.JSONDecodeError):
        pass
    finally:
        with clients_lock:
            if conn in clients:
                left_name = clients[conn]["name"]
                del clients[conn]
                broadcast({"type": "system", "text": f"{left_name} saiu da sala."})
        if conn in turn_order:
            turn_order.remove(conn)
        conn.close()
        broadcast_scoreboard()
        print(f"[SERVIDOR] Conexão encerrada: {addr}")


def main():
    servidor_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    servidor_socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    servidor_socket.bind((HOST, PORT))
    servidor_socket.listen()
    print(f"[SERVIDOR] Aguardando conexões em {HOST}:{PORT} ...")

    try:
        while True:
            conn, addr = servidor_socket.accept()
            print(f"[SERVIDOR] Nova conexão de {addr}")
            # cada cliente é atendido em uma thread independente (daemon=True
            # faz a thread encerrar automaticamente junto com o programa)
            threading.Thread(target=handle_client, args=(conn, addr), daemon=True).start()
    except KeyboardInterrupt:
        print("\n[SERVIDOR] Encerrando servidor...")
    finally:
        servidor_socket.close()


if __name__ == "__main__":
    main()
