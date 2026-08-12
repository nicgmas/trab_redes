"""
========================================================================
 CLIENTE (versão Pygame) - Jogo de Desenho e Adivinhação em Rede
========================================================================
Disciplina: Redes de Computadores
Trabalho: Interface de Programação de Rede (Sockets) - Cliente/Servidor
Linguagem: Python 3 (socket, threading, json da biblioteca padrão + pygame)

Esta é uma versão alternativa do cliente, usando **Pygame** em vez de
Tkinter, para ter liberdade total de estilização visual (cores, fontes,
formas arredondadas, layout customizado pixel a pixel). A lógica de
REDE é idêntica à versão Tkinter (mesmo protocolo JSON, mesmo servidor
`servidor.py` — não precisa mudar nada no servidor).

Pré-requisito extra (única dependência externa do projeto):
    pip install pygame

------------------------------------------------------------------------
>>> INOVAÇÃO DO GRUPO (trechos comentados como "MODIFICAÇÃO DO GRUPO") <<<
  1) Canvas de desenho compartilhado (Surface própria do Pygame),
     com traços transmitidos em tempo real pelo socket.
  2) Fila (queue.Queue) fazendo a ponte entre a thread de rede e o loop
     principal do Pygame — o mesmo princípio de thread-safety usado na
     versão Tkinter, adaptado para o game loop do Pygame.
  3) Widgets de interface (caixa de texto, botão, paleta de cores)
     implementados do zero, já que o Pygame não tem widgets prontos
     como o Tkinter — foi necessário programar cada um manualmente.
  4) Controle de permissão de desenho: só quem está "na vez" enxerga a
     paleta habilitada e consegue desenhar/limpar o quadro.
------------------------------------------------------------------------
"""

import socket
import threading
import json
import queue
import sys

import pygame

# ------------------------- PALETA VISUAL DO APLICATIVO -------------------------
NAVY = "#2F3C7E"
NAVY_DARK = "#232E63"
CORAL = "#F96167"
CORAL_DARK = "#E0555B"
GOLD = "#F9E795"
BG_LIGHT = "#F4F5FA"
CARD_BG = "#FFFFFF"
CARD_BORDER = "#E2E4EE"
TEXT_DARK = "#24272E"
TEXT_MUTED = "#6B7280"
WHITE = "#FFFFFF"
DISABLED_GRAY = "#C7CAD9"

PALETA_CORES = ["#1A1A2E", "#F96167", "#2F80ED", "#1DB954", "#F2994A", "#9B51E0"]
MEDALHAS = ["1º", "2º", "3º"]

# ------------------------- LAYOUT (posições fixas em pixels) -------------------------
WIDTH, HEIGHT = 1000, 680
STATUS_H = 60
CANVAS_X, CANVAS_Y, CANVAS_W, CANVAS_H = 24, 84, 620, 460
SIDEBAR_X, SIDEBAR_W = 668, 312
BOTTOM_Y, BOTTOM_H = 600, 80


def dim_color(hex_color, factor=0.45):
    """MODIFICAÇÃO DO GRUPO: mistura uma cor com cinza claro, usada para
    dar efeito visual de 'desabilitado' na paleta e no botão Limpar Tela
    quando o jogador não está na vez de desenhar."""
    c = pygame.Color(hex_color)
    gray = pygame.Color(DISABLED_GRAY)
    r = int(c.r * factor + gray.r * (1 - factor))
    g = int(c.g * factor + gray.g * (1 - factor))
    b = int(c.b * factor + gray.b * (1 - factor))
    return (r, g, b)


class InputBox:
    """MODIFICAÇÃO DO GRUPO: campo de texto construído manualmente, já que
    o Pygame não fornece widgets de interface prontos como o Tkinter."""

    def __init__(self, rect, font, placeholder="", text=""):
        self.rect = pygame.Rect(rect)
        self.font = font
        self.placeholder = placeholder
        self.text = text
        self.active = False

    def handle_event(self, event):
        """Retorna True se o usuário pressionou Enter dentro do campo."""
        if event.type == pygame.MOUSEBUTTONDOWN:
            self.active = self.rect.collidepoint(event.pos)
        elif event.type == pygame.KEYDOWN and self.active:
            if event.key == pygame.K_BACKSPACE:
                self.text = self.text[:-1]
            elif event.key == pygame.K_RETURN:
                return True
            elif event.unicode and event.unicode.isprintable():
                if self.font.size(self.text + event.unicode)[0] < self.rect.width - 20:
                    self.text += event.unicode
        return False

    def draw(self, screen):
        border = CORAL if self.active else CARD_BORDER
        pygame.draw.rect(screen, CARD_BG, self.rect, border_radius=8)
        pygame.draw.rect(screen, border, self.rect, width=2, border_radius=8)
        shown = self.text if self.text else self.placeholder
        color = TEXT_DARK if self.text else TEXT_MUTED
        surf = self.font.render(shown, True, color)
        screen.blit(surf, (self.rect.x + 12, self.rect.y + (self.rect.height - surf.get_height()) // 2))


class Button:
    """MODIFICAÇÃO DO GRUPO: botão retangular com cantos arredondados e
    efeito hover, também construído do zero (sem widget pronto)."""

    def __init__(self, rect, text, font, bg, fg=WHITE, bg_hover=None):
        self.rect = pygame.Rect(rect)
        self.text = text
        self.font = font
        self.bg = bg
        self.fg = fg
        self.bg_hover = bg_hover or bg
        self.enabled = True

    def draw(self, screen, mouse_pos):
        if not self.enabled:
            color = DISABLED_GRAY
        elif self.rect.collidepoint(mouse_pos):
            color = self.bg_hover
        else:
            color = self.bg
        pygame.draw.rect(screen, color, self.rect, border_radius=8)
        surf = self.font.render(self.text, True, self.fg if self.enabled else "#8A8DA0")
        screen.blit(surf, surf.get_rect(center=self.rect.center))

    def is_clicked(self, event):
        return (
            self.enabled and event.type == pygame.MOUSEBUTTONDOWN
            and event.button == 1 and self.rect.collidepoint(event.pos)
        )


class GameClient:
    def __init__(self):
        pygame.init()
        pygame.display.set_caption("Desenho e Adivinhação em Rede")
        self.screen = pygame.display.set_mode((WIDTH, HEIGHT))
        self.clock = pygame.time.Clock()

        self.font_body = pygame.font.SysFont("Segoe UI", 16) or pygame.font.Font(None, 20)
        self.font_small = pygame.font.SysFont("Segoe UI", 13)
        self.font_bold = pygame.font.SysFont("Segoe UI", 16, bold=True)
        self.font_label = pygame.font.SysFont("Segoe UI", 12, bold=True)
        self.font_header = pygame.font.SysFont("Georgia", 26, bold=True)
        self.font_status = pygame.font.SysFont("Segoe UI", 18, bold=True)

        self.state = "connect"   # "connect" ou "game"
        self.sock = None
        self.msg_queue = queue.Queue()

        self.is_drawer = False
        self.current_color = PALETA_CORES[0]
        self.drawing = False
        self.last_pos = None

        self.chat_lines = []      # lista de (texto, cor)
        self.score_lines = []     # lista de (texto, cor)
        self.status_text = "Aguardando início da partida..."
        self.status_bg = NAVY

        self.canvas_surface = pygame.Surface((CANVAS_W, CANVAS_H))
        self.canvas_surface.fill(WHITE)

        self._build_connect_widgets()
        self._build_game_widgets()

    # ------------------------- WIDGETS -------------------------
    def _build_connect_widgets(self):
        cx = WIDTH // 2
        self.ip_box = InputBox((cx - 150, 260, 300, 42), self.font_body, "127.0.0.1", "127.0.0.1")
        self.port_box = InputBox((cx - 150, 330, 300, 42), self.font_body, "5555", "5555")
        self.name_box = InputBox((cx - 150, 400, 300, 42), self.font_body, "Seu nome")
        self.connect_btn = Button((cx - 150, 465, 300, 46), "CONECTAR", self.font_bold, CORAL, WHITE, CORAL_DARK)
        self.connect_error = ""

    def _build_game_widgets(self):
        self.clear_btn = Button((SIDEBAR_X, 190, SIDEBAR_W, 38), "Limpar Tela", self.font_bold, NAVY, WHITE, NAVY_DARK)
        self.guess_box = InputBox((20, BOTTOM_Y + 20, 760, 42), self.font_body, "Digite seu palpite...")
        self.send_btn = Button((800, BOTTOM_Y + 20, 180, 42), "Enviar", self.font_bold, CORAL, WHITE, CORAL_DARK)

        self.palette_rects = []
        for i, c in enumerate(PALETA_CORES):
            rect = pygame.Rect(SIDEBAR_X + i * 42, 130, 32, 32)
            self.palette_rects.append((rect, c))

    # ------------------------- REDE -------------------------
    def send_json(self, obj):
        """Serializa o dicionário em JSON e envia pelo socket, usando
        \\n como delimitador (mesmo protocolo do servidor)."""
        try:
            data = (json.dumps(obj) + "\n").encode("utf-8")
            self.sock.sendall(data)
        except Exception:
            pass

    def receive_loop(self):
        """Roda em thread separada: bloqueia em recv() e empilha cada
        mensagem completa (delimitada por \\n) na fila thread-safe."""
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

    # MODIFICAÇÃO DO GRUPO: ponte segura entre a thread de rede e o loop
    # principal do Pygame (equivalente ao root.after() usado na versão Tkinter)
    def process_queue(self):
        try:
            while True:
                msg = self.msg_queue.get_nowait()
                self.handle_message(msg)
        except queue.Empty:
            pass

    def handle_message(self, msg):
        mtype = msg.get("type")

        if mtype == "draw":
            pygame.draw.line(
                self.canvas_surface, pygame.Color(msg.get("color", "#000000")),
                (msg["x1"], msg["y1"]), (msg["x2"], msg["y2"]), msg.get("width", 3)
            )
        elif mtype == "clear":
            self.canvas_surface.fill(WHITE)
        elif mtype == "chat":
            self._push_line(self.chat_lines, f"{msg['name']}: {msg['text']}", TEXT_DARK)
        elif mtype == "system":
            self._push_line(self.chat_lines, f"\u2726 {msg['text']}", CORAL)
        elif mtype == "turn_started":
            self.is_drawer = False
            self.status_text = f"Vez de: {msg['drawer']}    |    Palavra: {msg['hint']}"
            self.status_bg = NAVY
        elif mtype == "your_turn":
            self.is_drawer = True
            self.status_text = f"SUA VEZ DE DESENHAR!    Palavra: {msg['word']}"
            self.status_bg = CORAL
        elif mtype == "scoreboard":
            ranking = sorted(msg["scores"].items(), key=lambda x: -x[1])
            self.score_lines = []
            for i, (nome, pontos) in enumerate(ranking):
                prefixo = MEDALHAS[i] if i < 3 else f"{i + 1}º"
                self.score_lines.append((f"{prefixo}  {nome} — {pontos} pts", TEXT_DARK))

    @staticmethod
    def _push_line(lst, text, color, limite=200):
        lst.append((text, color))
        if len(lst) > limite:
            del lst[0]

    # ------------------------- TELA DE CONEXÃO -------------------------
    def handle_connect_event(self, event):
        enter_ip = self.ip_box.handle_event(event)
        enter_port = self.port_box.handle_event(event)
        enter_name = self.name_box.handle_event(event)
        if self.connect_btn.is_clicked(event) or enter_ip or enter_port or enter_name:
            self.try_connect()

    def try_connect(self):
        ip = self.ip_box.text.strip() or "127.0.0.1"
        try:
            port = int(self.port_box.text.strip() or "5555")
        except ValueError:
            self.connect_error = "Porta inválida."
            return
        name = self.name_box.text.strip() or "Jogador"

        try:
            self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            self.sock.settimeout(5)
            self.sock.connect((ip, port))
            self.sock.settimeout(None)
            self.send_json({"type": "join", "name": name})
            pygame.display.set_caption(f"Desenho e Adivinhação em Rede — {name}")
            threading.Thread(target=self.receive_loop, daemon=True).start()
            self.state = "game"
        except Exception as e:
            self.connect_error = f"Erro ao conectar: {e}"

    def draw_connect_screen(self, mouse_pos):
        self.screen.fill(NAVY)
        cx = WIDTH // 2
        title = self.font_header.render("Desenho & Adivinhação", True, WHITE)
        self.screen.blit(title, title.get_rect(center=(cx, 140)))
        subtitle = self.font_small.render("Jogo em rede com sockets TCP — versão Pygame", True, GOLD)
        self.screen.blit(subtitle, subtitle.get_rect(center=(cx, 175)))

        for label, box in [("IP DO SERVIDOR", self.ip_box), ("PORTA", self.port_box), ("SEU NOME", self.name_box)]:
            lbl = self.font_label.render(label, True, GOLD)
            self.screen.blit(lbl, (box.rect.x, box.rect.y - 20))
            box.draw(self.screen)

        self.connect_btn.draw(self.screen, mouse_pos)

        if self.connect_error:
            err = self.font_small.render(self.connect_error, True, CORAL)
            self.screen.blit(err, err.get_rect(center=(cx, 525)))

    # ------------------------- TELA DO JOGO -------------------------
    def handle_game_event(self, event):
        if self.guess_box.handle_event(event):
            self.send_guess()
        if self.send_btn.is_clicked(event):
            self.send_guess()

        self.clear_btn.enabled = self.is_drawer
        if self.clear_btn.is_clicked(event):
            self.canvas_surface.fill(WHITE)
            self.send_json({"type": "clear"})

        if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1 and self.is_drawer:
            for rect, color in self.palette_rects:
                if rect.collidepoint(event.pos):
                    self.current_color = color
            canvas_rect = pygame.Rect(CANVAS_X, CANVAS_Y, CANVAS_W, CANVAS_H)
            if canvas_rect.collidepoint(event.pos):
                self.drawing = True
                self.last_pos = (event.pos[0] - CANVAS_X, event.pos[1] - CANVAS_Y)

        elif event.type == pygame.MOUSEMOTION and self.drawing and self.is_drawer:
            local = (event.pos[0] - CANVAS_X, event.pos[1] - CANVAS_Y)
            local = (max(0, min(CANVAS_W, local[0])), max(0, min(CANVAS_H, local[1])))
            # MODIFICAÇÃO DO GRUPO: desenha localmente e envia o segmento
            # em tempo real para o servidor retransmitir aos demais
            pygame.draw.line(self.canvas_surface, pygame.Color(self.current_color), self.last_pos, local, 3)
            self.send_json({
                "type": "draw",
                "x1": self.last_pos[0], "y1": self.last_pos[1],
                "x2": local[0], "y2": local[1],
                "color": self.current_color, "width": 3,
            })
            self.last_pos = local

        elif event.type == pygame.MOUSEBUTTONUP and event.button == 1:
            self.drawing = False
            self.last_pos = None

    def send_guess(self):
        text = self.guess_box.text.strip()
        if text:
            self.send_json({"type": "guess", "text": text})
            self.guess_box.text = ""

    def draw_game_screen(self, mouse_pos):
        self.screen.fill(BG_LIGHT)

        # barra de status
        pygame.draw.rect(self.screen, self.status_bg, (0, 0, WIDTH, STATUS_H))
        status_surf = self.font_status.render(self.status_text, True, WHITE)
        self.screen.blit(status_surf, (24, (STATUS_H - status_surf.get_height()) // 2))

        # canvas de desenho (com moldura em card)
        card_rect = pygame.Rect(CANVAS_X - 4, CANVAS_Y - 4, CANVAS_W + 8, CANVAS_H + 8)
        pygame.draw.rect(self.screen, CARD_BG, card_rect, border_radius=6)
        pygame.draw.rect(self.screen, CARD_BORDER, card_rect, width=2, border_radius=6)
        self.screen.blit(self.canvas_surface, (CANVAS_X, CANVAS_Y))

        # paleta de cores
        self._draw_label("PALETA", SIDEBAR_X, 108)
        for rect, color in self.palette_rects:
            shown_color = color if self.is_drawer else dim_color(color)
            pygame.draw.rect(self.screen, shown_color, rect, border_radius=6)
            if self.is_drawer and color == self.current_color:
                pygame.draw.rect(self.screen, GOLD, rect.inflate(6, 6), width=3, border_radius=8)

        self.clear_btn.draw(self.screen, mouse_pos)

        # placar
        self._draw_label("PLACAR", SIDEBAR_X, 246)
        score_card = pygame.Rect(SIDEBAR_X, 268, SIDEBAR_W, 110)
        self._draw_card_with_lines(score_card, self.score_lines)

        # chat / palpites
        self._draw_label("CHAT / PALPITES", SIDEBAR_X, 392)
        chat_card = pygame.Rect(SIDEBAR_X, 414, SIDEBAR_W, 150)
        self._draw_card_with_lines(chat_card, self.chat_lines[-9:])

        # barra inferior (palpite)
        pygame.draw.rect(self.screen, NAVY, (0, BOTTOM_Y, WIDTH, BOTTOM_H))
        self.guess_box.draw(self.screen)
        self.send_btn.draw(self.screen, mouse_pos)

    def _draw_label(self, text, x, y):
        surf = self.font_label.render(text, True, TEXT_MUTED)
        self.screen.blit(surf, (x, y))

    def _draw_card_with_lines(self, rect, lines):
        pygame.draw.rect(self.screen, CARD_BG, rect, border_radius=6)
        pygame.draw.rect(self.screen, CARD_BORDER, rect, width=1, border_radius=6)
        self.screen.set_clip(rect)
        y = rect.y + 8
        for text, color in lines:
            surf = self.font_small.render(text, True, color)
            self.screen.blit(surf, (rect.x + 10, y))
            y += surf.get_height() + 5
            if y > rect.bottom:
                break
        self.screen.set_clip(None)

    # ------------------------- LOOP PRINCIPAL -------------------------
    def run(self):
        running = True
        while running:
            mouse_pos = pygame.mouse.get_pos()
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    running = False
                elif self.state == "connect":
                    self.handle_connect_event(event)
                else:
                    self.handle_game_event(event)

            if self.state == "game":
                self.process_queue()

            if self.state == "connect":
                self.draw_connect_screen(mouse_pos)
            else:
                self.draw_game_screen(mouse_pos)

            pygame.display.flip()
            self.clock.tick(60)

        if self.sock:
            try:
                self.sock.close()
            except Exception:
                pass
        pygame.quit()
        sys.exit()


if __name__ == "__main__":
    GameClient().run()
