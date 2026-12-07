/**
 * Runs the test files of one environment together, so a worker is reused, and
 * retires a worker after a set number of files, so it does not grow all run.
 *
 * **Under `isolate: false` vitest keeps a worker, and every module it has
 * evaluated, only while the next queued file asks for the same environment.**
 * When the head of the queue names another one, the worker is stopped and a
 * fresh one imports the setup, the environment and the application's module
 * graph again (`isEqualRunner` in vitest's pool). The default order (failed
 * first, then the longest cached duration, then file size where no result is
 * cached) interleaves the `node` and `jsdom` docblocks among the `happy-dom`
 * files: a worker was restarted at each change, and each new one read the
 * whole of `src/` through `tests/sourceModules.ts` again, at tens of seconds a
 * read.
 *
 * **Order only, never what a file runs in**: the environment is still read by
 * vitest and compared by the pool; a docblock this misreads costs a restart,
 * not a wrong environment. Within an environment the default order stands, so
 * a file that failed last run leads its own group, not the whole run. The
 * groups run smallest first, so the largest group's tail of small files is
 * what evens out the workers' last minutes.
 *
 * **A configured sequencer takes file shuffling over from vitest**, which then
 * neither shuffles the files nor warns. So `sequence.shuffle` shuffles each
 * group here by the run's seed, the groups kept whole. vitest reads
 * `sequence.shuffle.files` only to pick its own sequencer, so with this one
 * configured `{ files: true }` alone shuffles nothing, while
 * `sequence.shuffle: { tests: true }` on its own also shuffles files within
 * groups.
 *
 * It lives under `scripts/`, not `tests/`, because `vite.config.ts` imports it
 * and the image's build context strips `tests/`; `tests/imageBuildContext.test.ts`
 * refuses the build reading a file the image lacks.
 */

import { readFile } from "node:fs/promises";
import { isDeepStrictEqual } from "node:util";

import { BaseSequencer, ForksPoolWorker } from "vitest/node";
import type {
  PoolOptions,
  PoolRunnerInitializer,
  PoolTask,
  TestSequencer,
  TestSpecification,
  Vitest,
  WorkerRequest,
} from "vitest/node";

// vitest's own docblock patterns (`detectCodeBlock`), so a group here is a
// worker there.
const ENVIRONMENT = /@(?:vitest|jest)-environment\s+([\w-]+)\b/;
const OPTIONS = /@(?:vitest|jest)-environment-options\s+(.+)/;

async function environmentOf(spec: TestSpecification): Promise<string> {
  const code = await readFile(spec.moduleId, "utf-8").catch(() => "");
  const name = code.match(ENVIRONMENT)?.[1] ?? spec.project.config.environment;
  return `${spec.project.name}\0${name}\0${code.match(OPTIONS)?.[1] ?? ""}`;
}

/** vitest's seeded shuffle (`shuffle` in its runner), which it does not export. */
function shuffled<T>(items: readonly T[], seed: number): T[] {
  const out = [...items];
  let next = seed;
  for (let length = out.length; length > 0; ) {
    const x = Math.sin(next++) * 1e4;
    const index = Math.floor((x - Math.floor(x)) * length--);
    // Both indices are below the starting length, so neither read is a hole.
    const picked = out[index] as T;
    out[index] = out[length] as T;
    out[length] = picked;
  }
  return out;
}

export default class EnvironmentOrder implements TestSequencer {
  readonly #ctx: Vitest;

  constructor(ctx: Vitest) {
    this.#ctx = ctx;
  }

  async shard(files: TestSpecification[]): Promise<TestSpecification[]> {
    return new BaseSequencer(this.#ctx).shard(files);
  }

  async sort(files: TestSpecification[]): Promise<TestSpecification[]> {
    const sorted = await new BaseSequencer(this.#ctx).sort(files);
    const keyed = await Promise.all(
      sorted.map(async (spec) => [await environmentOf(spec), spec] as const),
    );
    const groups = new Map<string, TestSpecification[]>();
    for (const [key, spec] of keyed) {
      const group = groups.get(key) ?? [];
      group.push(spec);
      groups.set(key, group);
    }
    const { shuffle, seed } = this.#ctx.config.sequence;
    return [...groups.values()]
      .map((group) => (shuffle ? shuffled(group, seed) : group))
      .sort((a, b) => a.length - b.length)
      .flat();
  }
}

/**
 * vitest's `forks` pool, with a worker retired once it has run `files` test
 * files.
 *
 * **Grouping keeps a worker for a whole environment, and a worker keeps its
 * heap and its V8 coverage data for as long as it lives.** Measured at two
 * workers on one node: the grouped run peaked at the pod's 3Gi against 1984 MiB
 * before it, and four workers were killed at it. vitest retires a worker by
 * memory only in its `vm` pools (`memoryLimit`), so this pool caps a worker's
 * life by count instead, through `canReuse`, the pool interface's own hook
 * for whether a worker takes the next file.
 *
 * `canReuse` replaces vitest's environment check rather than adding to it, so
 * the check is repeated here: without it a `happy-dom` worker would run a
 * `node` file.
 *
 * The pool hooks (`canReuse`) are experimental in vitest 5.1.0, the version
 * `package.json` pins. An upgrade that stops calling `canReuse` costs memory,
 * not correctness: workers then live as long as the grouping lets them.
 */
export function recycledForks(files: number): PoolRunnerInitializer {
  return {
    name: "recycledForks",
    createPoolWorker: (options) => new RecycledFork(options, files),
  };
}

class RecycledFork extends ForksPoolWorker {
  override readonly name = "recycledForks";
  readonly #environment: PoolOptions["environment"];
  readonly #limit: number;
  #ran = 0;

  constructor(options: PoolOptions, limit: number) {
    super(options);
    this.#environment = options.environment;
    this.#limit = limit;
  }

  override send(message: WorkerRequest): void {
    if (message.type === "run" || message.type === "collect") {
      this.#ran += message.context.files.length;
    }
    super.send(message);
  }

  canReuse(task: PoolTask): boolean {
    const { name, options } = task.context.environment;
    return (
      this.#ran < this.#limit &&
      name === this.#environment.name &&
      isDeepStrictEqual(options, this.#environment.options)
    );
  }
}
