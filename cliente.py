"""
========================================================================
 CLIENTE - Jogo de Desenho e Adivinhação em Rede (estilo Pictionary)
========================================================================
Disciplina: Redes de Computadores
Trabalho: Interface de Programação de Rede (Sockets) - Cliente/Servidor
Linguagem: Python 3 (bibliotecas padrão: socket, threading, json, tkinter)

RESUMO DO FUNCIONAMENTO:
- Conecta-se ao servidor via socket TCP informando IP, porta e nome.
- Exibe uma interface gráfica (Tkinter) com:
    * Um Canvas onde o desenhista da vez desenha com o mouse
    * Paleta de cores e botão de limpar tela
    * Placar dos jogadores em tempo real
    * Área de chat para enviar palpites / conversar
- Uma thread dedicada fica recebendo mensagens do servidor continuamente,
  enquanto a thread principal cuida da interface gráfica.

------------------------------------------------------------------------
>>> INOVAÇÃO DO GRUPO (trechos comentados como "MODIFICAÇÃO DO GRUPO") <<<
  1) Canvas de desenho compartilhado: cada segmento de traço desenhado
     é enviado ao servidor em tempo real e redesenhado nos outros
     clientes (build_game_window / on_mouse_drag).
  2) Uso de fila (queue.Queue) + root.after() para atualizar a interface
     gráfica de forma segura a partir da thread de rede, já que o
     Tkinter não é thread-safe (process_queue).
  3) Controle de permissão de desenho: só quem está "na vez" pode usar
     o Canvas e a paleta de cores (set_drawing_enabled).
  4) Tela de conexão (IP/porta/nome) via Toplevel, deixando a aplicação
     pronta para testar em múltiplas máquinas da rede, não só localhost.
  5) Estilização visual customizada (paleta de cores navy/coral/dourado,
     fontes e espaçamento próprios) em vez do tema padrão do Tkinter,
     para dar uma identidade visual consistente com a apresentação.
------------------------------------------------------------------------
"""

import socket
import threading
import json
import queue
import tkinter as tk
from tkinter import font as tkfont

# ------------------------- PALETA VISUAL DO APLICATIVO -------------------------
# MODIFICAÇÃO DO GRUPO: cores centralizadas aqui facilitam trocar o "tema"
# do app inteiro alterando um único lugar.
NAVY = "#2F3C7E"
NAVY_DARK = "#232E63"
CORAL = "#F96167"
GOLD = "#F9E795"
BG_LIGHT = "#F4F5FA"
CARD_BG = "#FFFFFF"
TEXT_DARK = "#24272E"
TEXT_MUTED = "#6B7280"

PALETA_CORES = ["#1A1A2E", "#F96167", "#2F80ED", "#1DB954", "#F2994A", "#9B51E0"]


class GameClient:
    def __init__(self):
        self.sock = None
        self.msg_queue = queue.Queue()
        self.is_drawer = False
        self.current_color = PALETA_CORES[0]
        self.last_x = None
        self.last_y = None
        self.color_swatches = []   # referências aos widgets de cor (para seleção visual)

        self.root = tk.Tk()
        self.root.configure(bg=BG_LIGHT)
        self.root.withdraw()  # esconde a janela principal até conectar
        self.connect_dialog()

    # ------------------------- TELA DE CONEXÃO -------------------------
    def connect_dialog(self):
        top = tk.Toplevel()
        top.title("Conectar ao servidor")
        top.geometry("340x360")
        top.resizable(False, False)
        top.configure(bg=NAVY)

        header_font = tkfont.Font(family="Georgia", size=18, weight="bold")
        label_font = tkfont.Font(family="Helvetica", size=10, weight="bold")
        entry_font = tkfont.Font(family="Helvetica", size=12)

        tk.Label(top, text="🎨 Desenho & Adivinhação", bg=NAVY, fg="white",
                 font=header_font, wraplength=280, justify="center").pack(pady=(25, 5))
        tk.Label(top, text="Jogo em rede com sockets TCP", bg=NAVY, fg=GOLD,
                 font=("Helvetica", 10, "italic")).pack(pady=(0, 20))

        card = tk.Frame(top, bg=CARD_BG, padx=20, pady=20)
        card.pack(padx=25, fill=tk.BOTH, expand=True)

        def campo(rotulo, valor_padrao):
            tk.Label(card, text=rotulo, bg=CARD_BG, fg=TEXT_MUTED, font=label_font,
                     anchor="w").pack(fill=tk.X, pady=(8, 2))
            e = tk.Entry(card, font=entry_font, bg=BG_LIGHT, relief=tk.FLAT,
                         highlightthickness=1, highlightbackground="#D8DAE8",
                         highlightcolor=CORAL)
            e.insert(0, valor_padrao)
            e.pack(fill=tk.X, ipady=5)
            return e

        ip_entry = campo("IP DO SERVIDOR", "127.0.0.1")
        port_entry = campo("PORTA", "5555")
        name_entry = campo("SEU NOME", "")

        status_lbl = tk.Label(card, text="", fg=CORAL, bg=CARD_BG, font=("Helvetica", 9, "bold"))
        status_lbl.pack(pady=(8, 0))

        def do_connect():
            ip = ip_entry.get().strip()
            try:
                port = int(port_entry.get().strip())
            except ValueError:
                status_lbl.config(text="Porta inválida.")
                return
            name = name_entry.get().strip() or "Jogador"

            try:
                self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                self.sock.settimeout(5)
                self.sock.connect((ip, port))
                self.sock.settimeout(None)
                self.send_json({"type": "join", "name": name})

                top.destroy()
                self.root.deiconify()
                self.build_game_window(name)

                # thread separada só para ficar "escutando" o servidor
                threading.Thread(target=self.receive_loop, daemon=True).start()
                # verifica a fila de mensagens recebidas periodicamente
                self.root.after(50, self.process_queue)
            except Exception as e:
                status_lbl.config(text=f"Erro ao conectar: {e}")

        connect_btn = tk.Button(
            card, text="CONECTAR", command=do_connect, bg=CORAL, fg="white",
            activebackground="#e0555b", activeforeground="white",
            font=("Helvetica", 11, "bold"), relief=tk.FLAT, bd=0, cursor="hand2",
        )
        connect_btn.pack(fill=tk.X, ipady=8, pady=(16, 0))

        top.protocol("WM_DELETE_WINDOW", lambda: (top.destroy(), self.root.destroy()))
        top.grab_set()
        self.root.wait_window(top)

    # ------------------------- REDE -------------------------
    def send_json(self, obj):
        """Serializa o dicionário em JSON e envia pelo socket, usando
        \\n como delimitador (mesmo protocolo definido no servidor)."""
        try:
            data = (json.dumps(obj) + "\n").encode("utf-8")
            self.sock.sendall(data)
        except Exception:
            pass

    def receive_loop(self):
        """Roda em uma thread separada: fica bloqueado em recv() esperando
        dados do servidor e empilha cada mensagem completa na fila."""
        buffer = ""
        while True:
            try:
                chunk = self.sock.recv(4096)
                if not chunk:
                    break
                buffer += chunk.decode("utf-8")
                while "\n" in buffer:
                    line, buffer = buffer.split("\n", 1)
                    if line.strip():
                        self.msg_queue.put(json.loads(line))
            except Exception:
                break
        self.msg_queue.put({"type": "system", "text": "Conexão com o servidor perdida."})

    # MODIFICAÇÃO DO GRUPO: ponte segura entre a thread de rede e a GUI
    def process_queue(self):
        try:
            while True:
                msg = self.msg_queue.get_nowait()
                self.handle_message(msg)
        except queue.Empty:
            pass
        self.root.after(50, self.process_queue)

    def handle_message(self, msg):
        mtype = msg.get("type")

        if mtype == "draw":
            self.canvas.create_line(
                msg["x1"], msg["y1"], msg["x2"], msg["y2"],
                fill=msg.get("color", "black"), width=msg.get("width", 3),
                capstyle=tk.ROUND, smooth=True
            )
        elif mtype == "clear":
            self.canvas.delete("all")
        elif mtype == "chat":
            self.chat_box.insert(tk.END, f"  {msg['name']}: {msg['text']}")
            self.chat_box.itemconfig(tk.END, fg=TEXT_DARK)
            self.chat_box.see(tk.END)
        elif mtype == "system":
            self.chat_box.insert(tk.END, f"  ✦ {msg['text']}")
            self.chat_box.itemconfig(tk.END, fg=CORAL)
            self.chat_box.see(tk.END)
        elif mtype == "turn_started":
            self.is_drawer = False
            self.status_label.config(
                text=f"✏  Vez de: {msg['drawer']}    |    Palavra: {msg['hint']}",
                bg=NAVY, fg="white",
            )
            self.set_drawing_enabled(False)
        elif mtype == "your_turn":
            self.is_drawer = True
            self.status_label.config(
                text=f"🎨  SUA VEZ DE DESENHAR!    Palavra: {msg['word']}",
                bg=CORAL, fg="white",
            )
            self.set_drawing_enabled(True)
        elif mtype == "scoreboard":
            self.score_box.delete(0, tk.END)
            ranking = sorted(msg["scores"].items(), key=lambda x: -x[1])
            medalhas = ["🥇", "🥈", "🥉"]
            for i, (nome, pontos) in enumerate(ranking):
                prefixo = medalhas[i] if i < 3 else "  "
                self.score_box.insert(tk.END, f"  {prefixo} {nome} — {pontos} pts")

    def set_drawing_enabled(self, enabled):
        """MODIFICAÇÃO DO GRUPO: só habilita o desenho para quem está na vez."""
        state = tk.NORMAL if enabled else tk.DISABLED
        self.clear_btn.config(state=state, cursor="hand2" if enabled else "arrow")
        for swatch in self.color_swatches:
            swatch.config(state=state, cursor="hand2" if enabled else "arrow")

    # ------------------------- INTERFACE GRÁFICA -------------------------
    def build_game_window(self, name):
        self.root.title(f"Desenho e Adivinhação em Rede — {name}")
        self.root.configure(bg=BG_LIGHT)
        self.root.minsize(900, 620)

        # ---- Barra de status (topo) ----
        self.status_label = tk.Label(
            self.root, text="Aguardando início da partida...",
            font=("Helvetica", 13, "bold"), bg=NAVY, fg="white", pady=12,
        )
        self.status_label.pack(fill=tk.X)

        main_frame = tk.Frame(self.root, bg=BG_LIGHT, padx=14, pady=14)
        main_frame.pack(fill=tk.BOTH, expand=True)

        # ---- Canvas de desenho compartilhado ----
        canvas_card = tk.Frame(main_frame, bg=CARD_BG, bd=0,
                                highlightthickness=2, highlightbackground="#E2E4EE")
        canvas_card.grid(row=0, column=0, rowspan=6, padx=(0, 14), pady=0, sticky="n")
        self.canvas = tk.Canvas(canvas_card, width=600, height=440, bg="white",
                                 cursor="pencil", highlightthickness=0)
        self.canvas.pack(padx=4, pady=4)
        self.canvas.bind("<Button-1>", self.on_mouse_down)
        self.canvas.bind("<B1-Motion>", self.on_mouse_drag)
        self.canvas.bind("<ButtonRelease-1>", self.on_mouse_up)

        # ---- Painel lateral ----
        side = tk.Frame(main_frame, bg=BG_LIGHT, width=260)
        side.grid(row=0, column=1, rowspan=6, sticky="n")

        tk.Label(side, text="PALETA", bg=BG_LIGHT, fg=TEXT_MUTED,
                 font=("Helvetica", 9, "bold")).pack(anchor="w", pady=(0, 6))
        color_frame = tk.Frame(side, bg=BG_LIGHT)
        color_frame.pack(anchor="w", pady=(0, 10))
        self.color_swatches = []
        for c in PALETA_CORES:
            sw = tk.Button(
                color_frame, bg=c, width=2, height=1, relief=tk.FLAT, bd=0,
                activebackground=c, cursor="hand2",
                command=lambda c=c: self.set_color(c),
            )
            sw.pack(side=tk.LEFT, padx=3)
            self.color_swatches.append(sw)
        self._highlight_selected_color()

        self.clear_btn = tk.Button(
            side, text="🗑  Limpar Tela", command=self.clear_canvas,
            bg=NAVY, fg="white", activebackground=NAVY_DARK, activeforeground="white",
            relief=tk.FLAT, bd=0, font=("Helvetica", 10, "bold"), cursor="hand2",
        )
        self.clear_btn.pack(fill=tk.X, ipady=6, pady=(0, 18))

        tk.Label(side, text="PLACAR", bg=BG_LIGHT, fg=TEXT_MUTED,
                 font=("Helvetica", 9, "bold")).pack(anchor="w", pady=(0, 6))
        score_card = tk.Frame(side, bg=CARD_BG, highlightthickness=1, highlightbackground="#E2E4EE")
        score_card.pack(fill=tk.X, pady=(0, 18))
        self.score_box = tk.Listbox(
            score_card, height=6, bd=0, relief=tk.FLAT, bg=CARD_BG, fg=TEXT_DARK,
            font=("Helvetica", 11), highlightthickness=0, activestyle="none",
            selectbackground=GOLD, selectforeground=TEXT_DARK,
        )
        self.score_box.pack(fill=tk.BOTH, padx=6, pady=6)

        tk.Label(side, text="CHAT / PALPITES", bg=BG_LIGHT, fg=TEXT_MUTED,
                 font=("Helvetica", 9, "bold")).pack(anchor="w", pady=(0, 6))
        chat_card = tk.Frame(side, bg=CARD_BG, highlightthickness=1, highlightbackground="#E2E4EE")
        chat_card.pack(fill=tk.BOTH, expand=True)
        self.chat_box = tk.Listbox(
            chat_card, height=11, bd=0, relief=tk.FLAT, bg=CARD_BG, fg=TEXT_DARK,
            font=("Helvetica", 10), highlightthickness=0, activestyle="none",
            selectbackground=BG_LIGHT, selectforeground=TEXT_DARK,
        )
        self.chat_box.pack(fill=tk.BOTH, expand=True, padx=6, pady=6)

        # ---- Barra inferior: envio de palpites ----
        bottom_frame = tk.Frame(self.root, bg=NAVY, pady=10, padx=14)
        bottom_frame.pack(fill=tk.X, side=tk.BOTTOM)
        self.guess_entry = tk.Entry(
            bottom_frame, font=("Helvetica", 12), relief=tk.FLAT,
            highlightthickness=1, highlightbackground="#3B4896", highlightcolor=GOLD,
        )
        self.guess_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=6, padx=(0, 8))
        self.guess_entry.bind("<Return>", lambda e: self.send_guess())
        tk.Button(
            bottom_frame, text="Enviar ➤", command=self.send_guess,
            bg=CORAL, fg="white", activebackground="#e0555b", activeforeground="white",
            relief=tk.FLAT, bd=0, font=("Helvetica", 11, "bold"), cursor="hand2", padx=16,
        ).pack(side=tk.LEFT, ipady=6)

        self.set_drawing_enabled(False)
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

    def set_color(self, c):
        self.current_color = c
        self._highlight_selected_color()

    def _highlight_selected_color(self):
        """Desenha um contorno dourado ao redor da cor atualmente selecionada,
        para deixar claro visualmente qual cor está ativa no pincel."""
        for sw, c in zip(self.color_swatches, PALETA_CORES):
            if c == self.current_color:
                sw.config(highlightthickness=3, highlightbackground=GOLD, highlightcolor=GOLD)
            else:
                sw.config(highlightthickness=1, highlightbackground=BG_LIGHT)

    # ------------------------- EVENTOS DE DESENHO -------------------------
    def on_mouse_down(self, event):
        if not self.is_drawer:
            return
        self.last_x, self.last_y = event.x, event.y

    def on_mouse_drag(self, event):
        if not self.is_drawer or self.last_x is None:
            return
        x, y = event.x, event.y
        self.canvas.create_line(
            self.last_x, self.last_y, x, y,
            fill=self.current_color, width=3, capstyle=tk.ROUND, smooth=True
        )
        # MODIFICAÇÃO DO GRUPO: envia cada segmento desenhado em tempo
        # real para o servidor, que retransmite para os demais clientes
        self.send_json({
            "type": "draw",
            "x1": self.last_x, "y1": self.last_y,
            "x2": x, "y2": y,
            "color": self.current_color, "width": 3
        })
        self.last_x, self.last_y = x, y

    def on_mouse_up(self, event):
        self.last_x, self.last_y = None, None

    def clear_canvas(self):
        if self.is_drawer:
            self.canvas.delete("all")
            self.send_json({"type": "clear"})

    # ------------------------- CHAT / PALPITES -------------------------
    def send_guess(self):
        text = self.guess_entry.get().strip()
        if text:
            self.send_json({"type": "guess", "text": text})
            self.guess_entry.delete(0, tk.END)

    def on_close(self):
        try:
            self.sock.close()
        except Exception:
            pass
        self.root.destroy()

    def run(self):
        self.root.mainloop()


if __name__ == "__main__":
    client = GameClient()
    client.run()
