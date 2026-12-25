#!/usr/bin/env python3
import sys

import pd_command

if __name__ == "__main__":
    sys.exit(pd_command.run("plan_mode", sys.argv[1:]))
