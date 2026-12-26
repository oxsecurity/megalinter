import { MegaLinterRunner } from "./runner.js";
import { optionsDefinition } from "./options.js";

export class MegaLinterRunnerCli {
  async run(argv) {
    try {
      const megaLinter = new MegaLinterRunner();
      const options = optionsDefinition.parse(argv);
      const res = await megaLinter.run(options);
      process.exitCode = res.status;
    } catch (error) {
      // A TypeError or another subclass is a bug of the runner: its stack is needed
      if (error.name !== "Error" || argv.includes("--debug")) {
        throw error;
      }
      console.error(`ERROR: ${error.message}`);
      process.exitCode = 1;
    }
  }
}
