const fs = require("fs");
const path = require("path");
const readline = require("readline");

const {
  OUTPUT_DIR,
  NAV_TIMEOUT_MS,
  ensureOutputDir,
  loadPuppeteer,
  scrapeSlug,
} = require("./scraper_engine");

const DELAY_BETWEEN_SLUGS_MS = 2000;

function parseRunConfig() {
  const shardCountArg = Number(process.argv[2]);
  const shardIndexArg = Number(process.argv[3]);

  const shardCount =
    Number.isInteger(shardCountArg) && shardCountArg > 0 ? shardCountArg : 3;
  const shardIndex =
    Number.isInteger(shardIndexArg) && shardIndexArg >= 0 ? shardIndexArg : 0;

  if (shardIndex >= shardCount) {
    throw new Error(
      `Invalid shard index ${shardIndex}. Must be between 0 and ${shardCount - 1}.`,
    );
  }

  const shardOutputDir =
    shardCount === 1
      ? OUTPUT_DIR
      : path.join(OUTPUT_DIR, `shard_${shardIndex + 1}_of_${shardCount}`);
  const logsDir = path.join(OUTPUT_DIR, "logs");
  const logFileName =
    shardCount === 1
      ? "scrape_log.txt"
      : `scrape_log_shard_${shardIndex + 1}_of_${shardCount}.txt`;

  return {
    shardCount,
    shardIndex,
    shardOutputDir,
    logsDir,
    logFile: path.join(logsDir, logFileName),
    summaryFile: path.join(shardOutputDir, "scrape_summary.json"),
  };
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function logMessage(message, logFile) {
  const timestamp = new Date().toISOString();
  const logEntry = `[${timestamp}] ${message}`;
  console.log(logEntry);

  try {
    fs.appendFileSync(logFile, logEntry + "\n", "utf-8");
  } catch (_err) {
    // Ignore log write failures so scraping can continue.
  }
}

function initOutputAndLog(config) {
  ensureOutputDir(config.shardOutputDir);
  ensureOutputDir(config.logsDir);
  if (!fs.existsSync(config.logFile)) {
    fs.writeFileSync(
      config.logFile,
      `Scraping Session Started: ${new Date().toISOString()}\n`,
      "utf-8",
    );
  }
}

function selectShardSlugs(slugs, shardCount, shardIndex) {
  return slugs.filter((_slug, idx) => idx % shardCount === shardIndex);
}

async function readSlugsFromCSV(filePath) {
  const slugs = new Set();
  const fileStream = fs.createReadStream(filePath);
  const rl = readline.createInterface({
    input: fileStream,
    crlfDelay: Infinity,
  });

  let isFirstLine = true;
  for await (const line of rl) {
    if (isFirstLine) {
      isFirstLine = false;
      continue;
    }

    const parts = line.split(",");
    if (parts.length >= 2) {
      const slug = parts[1].trim();
      if (slug) {
        slugs.add(slug);
      }
    }
  }

  return Array.from(slugs);
}

async function scrapeSlugAndWrite(page, slug, outputDir) {
  try {
    const slugPayload = await scrapeSlug(page, slug);
    const outputPath = path.join(outputDir, `${slug}.json`);
    fs.writeFileSync(
      outputPath,
      JSON.stringify({ [slug]: slugPayload }, null, 2),
      "utf-8",
    );

    return { status: "success", slug, message: `Saved to ${slug}.json` };
  } catch (error) {
    return { status: "error", slug, message: error.message };
  }
}

async function scrapeAllSlugs() {
  const config = parseRunConfig();
  initOutputAndLog(config);

  const csvPath = path.join(__dirname, "all_state_slug_level", "jh_slug.csv");
  if (!fs.existsSync(csvPath)) {
    logMessage(`CSV file not found: ${csvPath}`, config.logFile);
    process.exit(1);
  }

  const allSlugs = await readSlugsFromCSV(csvPath);
  const slugs = selectShardSlugs(
    allSlugs,
    config.shardCount,
    config.shardIndex,
  );
  logMessage(
    `Shard ${config.shardIndex + 1}/${config.shardCount}: ${slugs.length} slugs selected from ${allSlugs.length} total`,
    config.logFile,
  );
  logMessage(`Output directory: ${config.shardOutputDir}`, config.logFile);

  const puppeteer = await loadPuppeteer();
  const browser = await puppeteer.launch({
    headless: false,
    defaultViewport: null,
    args: ["--no-sandbox", "--disable-setuid-sandbox"],
  });

  const page = await browser.newPage();
  page.setDefaultTimeout(NAV_TIMEOUT_MS);

  const results = {
    shard: {
      index: config.shardIndex,
      count: config.shardCount,
      outputDir: config.shardOutputDir,
    },
    success: [],
    failed: [],
    refreshed: [],
  };

  for (let i = 0; i < slugs.length; i++) {
    const slug = slugs[i];
    const outputFile = path.join(config.shardOutputDir, `${slug}.json`);

    if (fs.existsSync(outputFile)) {
      try {
        fs.unlinkSync(outputFile);
        logMessage(
          `[${i + 1}/${slugs.length}] Removed existing output for ${slug}; regenerating...`,
          config.logFile,
        );
        results.refreshed.push(slug);
      } catch (error) {
        logMessage(
          `[${i + 1}/${slugs.length}] Error removing old output for ${slug} - ${error.message}`,
          config.logFile,
        );
        results.failed.push({ slug, error: error.message });
        continue;
      }
    }

    logMessage(
      `[${i + 1}/${slugs.length}] Scraping ${slug}...`,
      config.logFile,
    );

    const result = await scrapeSlugAndWrite(page, slug, config.shardOutputDir);
    if (result.status === "success") {
      logMessage(`[${i + 1}/${slugs.length}] Success: ${slug}`, config.logFile);
      results.success.push(slug);
    } else {
      logMessage(
        `[${i + 1}/${slugs.length}] Error: ${slug} - ${result.message}`,
        config.logFile,
      );
      results.failed.push({ slug, error: result.message });
    }

    if (i < slugs.length - 1) {
      await sleep(DELAY_BETWEEN_SLUGS_MS);
    }
  }

  await browser.close();

  logMessage("========== SUMMARY ==========", config.logFile);
  logMessage(`Successful: ${results.success.length}`, config.logFile);
  logMessage(`Failed: ${results.failed.length}`, config.logFile);
  logMessage(`Refreshed existing: ${results.refreshed.length}`, config.logFile);

  if (results.failed.length > 0) {
    logMessage("Failed slugs:", config.logFile);
    results.failed.forEach((item) => {
      logMessage(`  - ${item.slug}: ${item.error}`, config.logFile);
    });
  }

  fs.writeFileSync(
    config.summaryFile,
    JSON.stringify(results, null, 2),
    "utf-8",
  );
  logMessage(`Summary saved to: ${config.summaryFile}`, config.logFile);
  logMessage(`Detailed logs saved to: ${config.logFile}`, config.logFile);
}

scrapeAllSlugs().catch((error) => {
  try {
    const config = parseRunConfig();
    logMessage(`Batch scraper failed: ${error.message}`, config.logFile);
  } catch (_error) {
    console.error(`Batch scraper failed: ${error.message}`);
  }
  process.exit(1);
});
