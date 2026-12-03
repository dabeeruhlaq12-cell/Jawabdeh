"""Chat with the bot in your terminal, no WhatsApp needed.

    python3 -m bot.cli            # uses Claude if ANTHROPIC_API_KEY is set, else offline mode
"""
from .engine import Engine


def main():
    eng = Engine()
    mode = type(eng.understand).__name__
    print(f"Jawabdeh bot ({mode}). Type a message, or 'quit'.\n")
    while True:
        try:
            text = input("you> ")
        except (EOFError, KeyboardInterrupt):
            break
        if text.strip().lower() in ("quit", "exit"):
            break
        for m in eng.handle("terminal", text):
            print("\nbot> " + m.replace("\n", "\n     ") + "\n")


if __name__ == "__main__":
    main()
