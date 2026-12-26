# Copyright 2025 Open Source Robotics Foundation, Inc.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

import json
from pathlib import Path

from ament_clang_tidy.main import has_clang_tidy_file
from ament_clang_tidy.main import is_unittest_source
from ament_clang_tidy.main import main
from ament_clang_tidy.main import relative_path
from ament_lint.test_helpers import TempFileWriter
import pytest


@pytest.fixture
def config_file(tmp_path):
    """
    Return the path of a config file which enables some checks.

    Depending on how clang-tidy was built, no checks may be enabled by default.
    """
    path = tmp_path / 'clang-tidy.yaml'
    path.write_text("Checks: 'clang-diagnostic-*,bugprone-*'\n")
    return str(path)


def test_is_unittest_source():
    package = 'ament_clang_tidy'
    assert is_unittest_source(
        package, r'C:\workspace\src\ament_clang_tidy\test\test_execution.cpp')
    assert is_unittest_source(
        package, '/workspace/src/ament_clang_tidy/test/test_execution.cpp')
    assert not is_unittest_source(
        package, r'C:\workspace\src\ament_clang_tidy\src\main.cpp')


def test_relative_path(monkeypatch):
    assert relative_path(str(Path.cwd() / 'src' / 'main.cpp')) == str(Path('src') / 'main.cpp')

    def raise_value_error(path):
        raise ValueError("path is on mount 'C:', start on mount 'W:'")

    # on Windows, relpath() raises if the path is on a different drive
    monkeypatch.setattr('os.path.relpath', raise_value_error)
    assert relative_path(r'C:\workspace\src\main.cpp') == r'C:\workspace\src\main.cpp'


def test_has_clang_tidy_file(tmp_path):
    source_file = tmp_path / 'package' / 'src' / 'main.cpp'
    assert not has_clang_tidy_file(str(source_file))

    (tmp_path / 'package').mkdir()
    (tmp_path / 'package' / '.clang-tidy').write_text("Checks: 'bugprone-*'\n")
    assert has_clang_tidy_file(str(source_file))


def write_compile_commands(directory, source):
    """Write a source file and a compilation database for it into a directory."""
    source_file = directory / 'test.cpp'
    source_file.write_text(source)
    compile_commands = [
        {
            'directory': str(directory),
            'command': 'c++ -c %s' % source_file,
            'file': str(source_file),
        }
    ]
    compile_commands_file = directory / 'compile_commands.json'
    compile_commands_file.write_text(json.dumps(compile_commands))
    return str(compile_commands_file)


def test_clang_tidy_default_checks(tmp_path, capfd):
    """Test that some checks are enabled if there is no configuration."""
    # the static analyzer is not enabled by default in newer versions of clang-tidy
    source = 'int main() { int *p = nullptr; return *p; }'
    rc = main(argv=[write_compile_commands(tmp_path, source)])
    assert rc == 1, 'Expected clang tidy to find an issue'
    assert 'clang-analyzer-core.NullDereference' in capfd.readouterr().out


def test_clang_tidy_file_overrides_default_checks(tmp_path):
    """Test that the default checks are not added to the ones of a .clang-tidy file."""
    (tmp_path / '.clang-tidy').write_text("Checks: '-*,bugprone-*'\n")
    source = 'int main() { int *p = nullptr; return *p; }'
    rc = main(argv=[write_compile_commands(tmp_path, source)])
    assert rc == 0, 'Clang tidy found issues'


def test_clang_tidy_execution():
    """Test that clang tidy can be executed on a simple C++ file, via ament_clang_tidy."""
    with TempFileWriter('int main() { return 0; }', 'test.cpp') as temp_file_path:
        temp_dir = Path(temp_file_path).parent

        # Create compile_commands.json
        compile_commands = [
            {
                'directory': str(temp_dir),
                'command': 'c++ -c test.cpp',
                'file': str(temp_file_path),
            }
        ]
        compile_commands_json = json.dumps(compile_commands)
        with TempFileWriter(
            compile_commands_json, 'compile_commands.json'
        ) as compile_commands_path:
            rc = main(argv=[str(compile_commands_path)])
            assert rc == 0, 'Clang tidy found issues'


def test_clang_tidy_failure(tmp_path):
    """Test that a failure to run clang tidy is not reported as a success."""
    config_file = tmp_path / 'clang-tidy.yaml'
    # clang-tidy refuses to run if no checks are enabled
    config_file.write_text("Checks: '-*'\n")

    with TempFileWriter('int main() { return 0; }', 'test.cpp') as temp_file_path:
        temp_dir = Path(temp_file_path).parent

        compile_commands = [
            {
                'directory': str(temp_dir),
                'command': 'c++ -c test.cpp',
                'file': str(temp_file_path),
            }
        ]
        with TempFileWriter(
            json.dumps(compile_commands), 'compile_commands.json'
        ) as compile_commands_path:
            xunit_file = tmp_path / 'result.xunit.xml'
            rc = main(argv=[
                str(compile_commands_path),
                '--config', str(config_file),
                '--xunit-file', str(xunit_file)])
            assert rc == 1, 'Expected the clang tidy failure to be reported'
            xml = xunit_file.read_text()
            assert 'failures="1"' in xml
            assert 'clang-tidy failed with error code' in xml


def test_clang_tidy_extra_arg(config_file):
    """Test that --extra-arg is forwarded to the compiler command line."""
    source = (
        '#ifndef EXTRA_ARG_DEFINE\n'
        '#error "missing define"\n'
        '#endif\n'
        'int main() { return 0; }'
    )
    with TempFileWriter(source, 'test.cpp') as temp_file_path:
        temp_dir = Path(temp_file_path).parent

        compile_commands = [
            {
                'directory': str(temp_dir),
                'command': 'c++ -c %s' % temp_file_path,
                'file': str(temp_file_path),
            }
        ]
        with TempFileWriter(
            json.dumps(compile_commands), 'compile_commands.json'
        ) as compile_commands_path:
            argv = [str(compile_commands_path), '--config', config_file]
            rc = main(argv=argv)
            assert rc == 1, 'Expected an error without the extra argument'

            rc = main(argv=argv + ['--extra-arg=-DEXTRA_ARG_DEFINE'])
            assert rc == 0, 'Clang tidy found issues'


def test_clang_tidy_relative_path(config_file, tmp_path):
    """Test that issues reported with a relative path are not missed."""
    with TempFileWriter('#error "always fails"', 'test.cpp') as temp_file_path:
        temp_dir = Path(temp_file_path).parent

        compile_commands = [
            {
                'directory': str(temp_dir),
                'command': 'c++ -c test.cpp',
                'file': 'test.cpp',
            }
        ]
        with TempFileWriter(
            json.dumps(compile_commands), 'compile_commands.json'
        ) as compile_commands_path:
            xunit_file = tmp_path / 'result.xunit.xml'
            rc = main(argv=[
                str(compile_commands_path),
                '--config', config_file,
                '--xunit-file', str(xunit_file)])
            xml = xunit_file.read_text()
            assert rc == 1, 'Expected clang tidy to find an issue'
            assert 'failures="1"' in xml
            assert 'tests="1"' in xml
            assert str(temp_file_path) in xml
