# Alt-Text-Generator KTZH

**Automagically generate German alt text for web images using AI.**

![GitHub License](https://img.shields.io/github/license/machinelearningzh/alt-text-generator)
[![Python 3.12+](https://img.shields.io/badge/python-3.12+-blue.svg)](https://github.com/machinelearningzh/alt-text-generator)
[![GitHub Stars](https://img.shields.io/github/stars/machinelearningZH/alt-text-generator.svg)](https://github.com/machinelearningZH/alt-text-generator/stargazers)
[![GitHub Issues](https://img.shields.io/github/issues/machinelearningZH/alt-text-generator.svg)](https://github.com/machinelearningZH/alt-text-generator/issues)
[![GitHub Pull Requests](https://img.shields.io/github/issues-pr/machinelearningZH/alt-text-generator.svg)](https://github.com/machinelearningZH/alt-text-generator/pulls)
[![Current Version](https://img.shields.io/badge/version-0.1.0-green.svg)](https://github.com/machinelearningZH/alt-text-generator)
<a href="https://github.com/astral-sh/ruff"><img alt="linting - Ruff" class="off-glb" loading="lazy" src="https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json"></a>

![Screenshot of the Alt-Text-Generator Streamlit web interface](_imgs/app_ui.png)

## Features

- **Web App and CLI**: Analyze images on HTTP(S) pages, upload an image in the Streamlit web app, or process single images and URL lists from the command line.
- **AI-Powered German Alt Text**: Generates German alt-text drafts through OpenRouter.
- **Context-Aware**: Uses image content, surrounding page text (headings, captions, paragraphs), and any existing `alt` attribute.
- **Excel and JSON Export**: Exports drafts, generation failures, and the status of each original `alt` attribute (missing, empty, or present).
- **Parallel Processing**: Processes multiple images concurrently with a configurable number of parallel workers.
- **Multiple Image Formats**: Web scraping supports JPEG, PNG, and WebP. Web uploads also accept single-page TIFF, and the CLI accepts JPEG, PNG, WebP, GIF, and single-page TIFF.

## Installation

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and use Python 3.12 or later:

```bash
git clone https://github.com/machinelearningZH/alt-text-generator.git
cd alt-text-generator
uv sync
```

## Configuration

Set your OpenRouter API key as an environment variable:

```bash
export OPENROUTER_API_KEY="your_api_key_here"
```

Or place it in a `.env` file in the project root (the path is configurable via `env_file` in `config.yaml`):

```dotenv
OPENROUTER_API_KEY=your_api_key_here
```

Other settings live in `config.yaml`:

- **Model and retries**: `llm.default_model` selects the OpenRouter model. If a response is cut off by the token limit (`llm.max_tokens`), it is retried once with `llm.retry_max_tokens` (when set higher).
- **Limits and context**: Controls download size limits, how much surrounding page text is sent, and the maximum number of images processed per page in the web interface (`ui.max_page_images`).
- **Image preparation**: Images are validated and resized to the configured limits before being sent to the AI model. Single-page TIFFs are converted to WebP, and animated images use their first frame.
- **Logging**: Application logs are written as JSON to `stderr`.

## Usage

> [!WARNING]
> Images and their surrounding text are sent to [OpenRouter](https://openrouter.ai/) for processing by the configured AI provider. Submit only non-sensitive, public information.

### Streamlit Web Interface

Start the web app locally:

```bash
uv run streamlit run main.py --server.address 127.0.0.1
```

You can also run `make run` (supports `HOST` and `PORT`, defaulting to `127.0.0.1:8501`).

Open <http://localhost:8501> in your browser. Run the web interface locally or restrict access to trusted users: the server fetches the supplied web pages and the image URLs they reference. Download limits apply to the final HTTP response after redirects.

### Command-Line Interface

Run the CLI with the convenience wrapper `./generate-alt-text-cli`, directly with `uv run python _cli/cli.py`, or via `make cli CLI_ARGS="..."`.

#### Quick Examples

```bash
# Single local file or image URL
./generate-alt-text-cli single photo.jpg --context "Swiss building in Zurich from 2025"

# List of image URLs from a text file
./generate-alt-text-cli batch _cli/sample_image_urls.txt --output results.json

# All supported images on a webpage
./generate-alt-text-cli scrape https://example.com --output webpage_images.xlsx --format excel

# Multiple webpages from a text file
./generate-alt-text-cli websites _cli/sample_website_urls.txt --output all_websites.xlsx --format excel
```

#### Commands

- **`single <image>`**: Generate alt text for one local image path, local `file://` URI, or HTTP(S) image URL (also accepts GIF and single-page TIFF).
  - `--context`, `-c`: Additional context for the image (default: empty).
  - `--alt-text`, `-a`: Existing alt text to improve. Omit this flag when there is no `alt` attribute, or pass `--alt-text ""` for an explicitly empty `alt=""` attribute.
- **`batch <file>`**: Process image URLs listed one per line in a text file (blank lines and lines starting with `#` are ignored).
  - `--context`, `-c`: Additional context applied to all images (default: empty).
  - Supports the shared batch options below.
- **`scrape <url>`**: Scrape and process all supported images found on a webpage.
  - Supports the shared batch options below.
- **`websites <file>`**: Scrape and process images from multiple webpage URLs listed one per line in a text file (blank lines and `#` comments are ignored).
  - Supports the shared batch options below.

#### Shared Batch Options (`batch`, `scrape`, `websites`)

- `--workers`, `-w`: Number of parallel workers (default: `llm.max_workers` in `config.yaml`).
- `--output`, `-o`: Path to write the exported results.
- `--format`, `-f`: Output format: `json` or `excel` (default: `json`).

Batch reports distinguish missing and empty `alt` attributes and include rows where no draft could be generated. The CLI exits with status `1` if a command produces no drafts, even when an output file was written.

## Project Information

This tool was developed for the cantonal administration of Zurich to help content creators draft accessible German alt text for web images in line with web accessibility standards.

## Project Team

- **Simone Luchetta, Hannes Weber** – [Team Informationszugang & Dialog, Staatskanzlei](https://www.zh.ch/de/staatskanzlei/digitale-verwaltung/team.html)
- **Céline Colombo** – [Koordinationsstelle Teilhabe, Amt für Statistik und Daten](https://www.zh.ch/de/politik-staat/teilhabe.html)
- **Chantal Amrhein, Jonas Egloff, Patrick Arnecke** – [Amt für Statistik und Daten, Team Data](https://www.zh.ch/de/direktion-der-justiz-und-des-innern/amt-fuer-statistik-und-daten.html)

Thanks to **Corinna Grobe**, **Thomas Hofer**, and **Roger Zedi** for their valuable contributions.

## Feedback and Contributing

We welcome feedback and contributions! [Email us](mailto:datashop@statistik.zh.ch) or open an issue or pull request.

### Development and Testing

We use [`ruff`](https://docs.astral.sh/ruff/) for linting and formatting and `pytest` for tests:

```bash
uv run pytest
```

Or use the `Makefile` targets:

```bash
make test          # Run pytest
make lint          # Run Ruff lint checks
make format        # Format Python files with Ruff
make check         # Run lint, format-check, and test
```

> [!NOTE]
> The Ruff `Makefile` targets require `ruff` to be installed in the `uv` environment or available on your `PATH`.

## License

This project is licensed under the MIT License. See the [LICENSE](LICENSE) file for details.

## Disclaimer

This software incorporates AI models and has been developed according to and with the intent to be used under Swiss law. Please be aware that the EU Artificial Intelligence Act (EU AI Act) may, under certain circumstances, be applicable to your use of the software. You are solely responsible for ensuring that your use of the software as well as the underlying AI models complies with all applicable local, national and international laws and regulations. By using this software, you acknowledge and agree (a) that it is your responsibility to assess which laws and regulations, in particular regarding the use of AI technologies, are applicable to your intended use and to comply therewith, and (b) that you will hold us harmless from any action, claims, liability or loss in respect of your use of the software.
