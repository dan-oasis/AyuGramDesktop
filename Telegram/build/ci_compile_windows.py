import argparse
import locale
import os
from pathlib import Path
import re
import subprocess
import sys


SOURCES = (
    'ayu/ayu_lang.cpp',
    'ayu/ayu_settings.cpp',
    'ayu/ui/components/avatar_corners_preview.cpp',
    'ayu/ui/components/message_preview.cpp',
    'ayu/ui/settings/settings_ayu.cpp',
    'ayu/ui/settings/settings_general.cpp',
    'ayu/ui/settings/settings_main.cpp',
    'ayu/utils/nickname_filter.cpp',
    'data/data_peer.cpp',
    'history/history_inner_widget_accessibility.cpp',
    'history/history_item.cpp',
    'history/history_item_components.cpp',
    'history/history_item_text.cpp',
    'history/view/history_view_bottom_info.cpp',
    'history/view/history_view_reply.cpp',
    'history/view/media/history_view_dice.cpp',
    'lang/lang_instance.cpp',
    'settings/settings_experimental.cpp',
    'window/mtelegram_tools.cpp',
)
DIAGNOSTIC = re.compile(
    r'\b(?:fatal error|error)\s+(?:C|LNK|D)\d+\b|'
    r'\b(?:fatal error|error):|^FAILED:|^ninja: error:', re.IGNORECASE)


def escape_annotation(value):
    return value.replace('%', '%25').replace('\r', '%0D').replace('\n', '%0A')


def compile_and_report(command, stage, log_dir):
    log_file = log_dir / (stage + '.log')
    errors = []
    last_lines = []
    with log_file.open('w', encoding='utf-8') as output:
        process = subprocess.Popen(
            command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding=locale.getpreferredencoding(False), errors='replace',
        )
        for line in process.stdout:
            print(line, end='', flush=True)
            output.write(line)
            output.flush()
            message = line.rstrip()
            last_lines.append(message)
            if len(last_lines) > 30:
                last_lines.pop(0)
            if DIAGNOSTIC.search(message) and message not in errors:
                errors.append(message)
        status = process.wait()
    if status == 0:
        return 0

    diagnostics = errors or last_lines
    annotations = [line for line in diagnostics if not line.startswith('FAILED:')] or diagnostics
    report = log_dir / (stage + '-errors.txt')
    report.write_text('\n'.join(diagnostics) + '\n', encoding='utf-8')
    for message in annotations[:10]:
        print('::error::' + escape_annotation(message[:2000]), flush=True)
    summary = os.environ.get('GITHUB_STEP_SUMMARY')
    if summary:
        with open(summary, 'a', encoding='utf-8') as stream:
            stream.write(f'### {stage} failed (exit {status})\n\n')
            stream.write('Download the build-diagnostics artifact for the full output.\n\n')
            stream.write('```text\n')
            stream.write('\n'.join(diagnostics[:50]).replace('```', "'''"))
            stream.write('\n```\n')
    return status


def preflight_targets(build_dir):
    result = subprocess.run(
        ['ninja', '-C', str(build_dir), '-f', 'build-Debug.ninja', '-t', 'targets', 'all'],
        check=True, capture_output=True, text=True,
        encoding=locale.getpreferredencoding(False), errors='replace',
    )
    targets = []
    matched = set()
    for line in result.stdout.splitlines():
        target, separator, rule = line.rpartition(': ')
        if not separator or 'CXX_COMPILER' not in rule:
            continue
        normalized = target.replace('\\', '/').lower()
        for source in SOURCES:
            if normalized.endswith('/sourcefiles/' + source.lower() + '.obj'):
                targets.append(target)
                matched.add(source)
                break
    missing = set(SOURCES) - matched
    if missing:
        print('Preflight object targets not found: ' + ', '.join(sorted(missing)), flush=True)
    return list(dict.fromkeys(targets))


def main():
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    parser = argparse.ArgumentParser()
    parser.add_argument('--build-dir', default='out')
    parser.add_argument('--log-dir', default='build-diagnostics')
    args = parser.parse_args()
    build_dir = Path(args.build_dir)
    log_dir = Path(args.log_dir)
    log_dir.mkdir(parents=True, exist_ok=True)
    command = ['cmake', '--build', str(build_dir), '--config', 'Debug', '--parallel', '2']
    try:
        targets = preflight_targets(build_dir)
    except (OSError, subprocess.CalledProcessError) as e:
        print(f'Preflight target discovery failed; continuing with full build: {e}', flush=True)
        targets = []
    if targets:
        print(f'Compiling {len(targets)} changed-source objects first.', flush=True)
        status = compile_and_report(command + ['--target', *targets, '--', '-k', '0'],
                                    'preflight', log_dir)
        if status:
            return status
    return compile_and_report(command + ['--', '-k', '0'], 'compile', log_dir)


if __name__ == '__main__':
    sys.exit(main())
