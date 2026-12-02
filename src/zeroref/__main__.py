from zeroref.cli import entry

# The guard keeps multiprocessing "spawn" workers from re-running the CLI.
if __name__ == "__main__":
    entry()
