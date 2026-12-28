#!/usr/bin/env python3
import sys

import pd_command

if __name__ == "__main__":
    sys.exit(pd_command.run("curate_tests", sys.argv[1:]))
