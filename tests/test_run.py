import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import run
from run import (
    parse_versions,
    apply_repo_patches,
    checkout_submodule_version,
    build_target,
    physical_target_for,
    postprocess_variant_artifacts,
    apply_builder_idf_patches,
    update_component_versions,
)


class RunScriptTests(unittest.TestCase):
    def test_parse_versions_extracts_repo_and_component_versions(self):
        versions = """lib-builder: master 43a8f6d
esp-idf: v5.5.4 735507283d
arduino: master 6cb835025
espressif__cbor: 0.6.1~4
"""

        parsed = parse_versions(versions)

        self.assertEqual(parsed["repos"]["lib-builder"], ("master", "43a8f6d"))
        self.assertEqual(parsed["repos"]["esp-idf"], ("v5.5.4", "735507283d"))
        self.assertEqual(parsed["components"]["espressif__cbor"], "0.6.1~4")

    def test_apply_repo_patches_appends_and_copies_files(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            repo_dir = Path(tmpdir)
            target_file = repo_dir / "README.md"
            target_file.write_text("hello\n", encoding="utf-8")
            patch_dir = repo_dir / "patches"
            patch_dir.mkdir()
            (patch_dir / "README.md.append").write_text("world\n", encoding="utf-8")
            (patch_dir / "config.txt").write_text("config\n", encoding="utf-8")

            apply_repo_patches(repo_dir, patch_dir)

            self.assertEqual(target_file.read_text(encoding="utf-8"), "hello\nworld\n")
            self.assertEqual((repo_dir / "config.txt").read_text(encoding="utf-8"), "config\n")

    def test_update_component_versions_pins_cjson_to_published_version(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            repo_dir = Path(tmpdir)
            component_manifest = repo_dir / "idf_component.yml"
            component_manifest.write_text(
                "dependencies:\n"
                "  espressif/cjson:\n"
                '    version: "3.7.19~2"\n'
                "    rules:\n"
                "      - if: idf_version >= 6.0\n",
                encoding="utf-8",
            )

            update_component_versions(repo_dir, {"espressif__cjson": "1.7.19~2"})

            self.assertIn('version: "1.7.19~2"', component_manifest.read_text(encoding="utf-8"))

    def test_apply_builder_idf_patches_marks_prepared_checkout(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            idf_dir = root / "idf"
            patch_dir = root / "builder" / "patches" / "idf"
            idf_dir.mkdir()
            patch_dir.mkdir(parents=True)
            patch_path = patch_dir / "fix.diff"
            patch_path.write_text(
                "diff --git a/source.c b/source.c\n"
                "--- a/source.c\n"
                "+++ b/source.c\n"
                "@@ -1 +1 @@\n"
                "-old\n"
                "+new\n",
                encoding="utf-8",
            )
            (idf_dir / "source.c").write_text("old\n", encoding="utf-8")

            apply_builder_idf_patches(idf_dir, patch_dir.parents[1])

            self.assertEqual((idf_dir / "source.c").read_text(encoding="utf-8"), "new\n")
            self.assertEqual(
                (idf_dir / ".mylibbuilder-idf-patches-applied").read_text(encoding="utf-8"),
                "fix.diff\n",
            )

    def test_checkout_submodule_version_raises_for_missing_commit(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            repo_dir = Path(tmpdir)
            subprocess.run(["git", "init"], cwd=repo_dir, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=repo_dir, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            subprocess.run(["git", "config", "user.name", "Test User"], cwd=repo_dir, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            (repo_dir / "README.md").write_text("hello\n", encoding="utf-8")
            subprocess.run(["git", "add", "README.md"], cwd=repo_dir, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            subprocess.run(["git", "commit", "-m", "init"], cwd=repo_dir, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

            with self.assertRaises(RuntimeError):
                checkout_submodule_version(repo_dir, ("master", "deadbeef"))

    def test_checkout_submodule_version_skips_recursive_submodule_fetches(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            repo_dir = Path(tmpdir)
            subprocess.run(["git", "init"], cwd=repo_dir, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=repo_dir, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            subprocess.run(["git", "config", "user.name", "Test User"], cwd=repo_dir, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            subprocess.run(["git", "branch", "-M", "master"], cwd=repo_dir, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

            remote_dir = repo_dir / "remote.git"
            subprocess.run(["git", "init", "--bare", str(remote_dir)], cwd=repo_dir, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            subprocess.run(["git", "remote", "add", "origin", str(remote_dir)], cwd=repo_dir, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

            (repo_dir / ".gitmodules").write_text("[submodule \"dummy\"]\n\tpath = submod\n\turl = https://example.invalid/nope\n", encoding="utf-8")
            (repo_dir / "submod").mkdir()
            (repo_dir / "submod" / ".keep").write_text("x\n", encoding="utf-8")
            subprocess.run(["git", "config", "submodule.recurse", "true"], cwd=repo_dir, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            subprocess.run(["git", "add", ".gitmodules", "submod"], cwd=repo_dir, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            subprocess.run(["git", "commit", "-m", "init"], cwd=repo_dir, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            subprocess.run(["git", "push", "-u", "origin", "master"], cwd=repo_dir, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

            checkout_submodule_version(repo_dir, ("master", ""))

    def test_ensure_idf_environment_uses_espressif_github_assets_mirror(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            idf_dir = Path(tmpdir)
            install_script = idf_dir / "install.sh"
            install_script.write_text("#!/bin/bash\n", encoding="utf-8")
            submodules = dict(run.SUBMODULES)
            submodules["esp-idf"] = idf_dir

            with mock.patch.object(run, "SUBMODULES", submodules), \
                 mock.patch.dict(run.os.environ, {}, clear=True), \
                 mock.patch.object(run.subprocess, "run") as subprocess_run:
                run.ensure_idf_environment()

            subprocess_run.assert_called_once_with(
                ["bash", str(install_script)],
                cwd=idf_dir,
                check=True,
                env={"IDF_GITHUB_ASSETS": "dl.espressif.com/github_assets"},
            )

    def test_ensure_idf_environment_preserves_configured_mirror(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            idf_dir = Path(tmpdir)
            (idf_dir / "install.sh").write_text("#!/bin/bash\n", encoding="utf-8")
            submodules = dict(run.SUBMODULES)
            submodules["esp-idf"] = idf_dir

            with mock.patch.object(run, "SUBMODULES", submodules), \
                 mock.patch.dict(
                     run.os.environ,
                     {"IDF_GITHUB_ASSETS": "mirror.example.invalid/github_assets"},
                     clear=True,
                 ), \
                 mock.patch.object(run.subprocess, "run") as subprocess_run:
                run.ensure_idf_environment()

            self.assertEqual(
                subprocess_run.call_args.kwargs["env"]["IDF_GITHUB_ASSETS"],
                "mirror.example.invalid/github_assets",
            )

    def test_build_target_passes_target_to_build_sh(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            builder_dir = Path(tmpdir)
            submodules = dict(run.SUBMODULES)
            submodules["esp32-arduino-lib-builder"] = builder_dir
            submodules["esp-idf"] = builder_dir / "esp-idf"

            with mock.patch.object(run, "SUBMODULES", submodules), \
                 mock.patch.object(run, "ensure_system_dependencies"), \
                 mock.patch.object(run, "ensure_idf_environment"), \
                 mock.patch.object(run.subprocess, "run") as subprocess_run:
                build_target("esp32")

            subprocess_run.assert_called_once()
            self.assertEqual(subprocess_run.call_args.args[0], ["bash", "-c", 'source "$IDF_PATH/export.sh" >/dev/null && exec bash build.sh -t esp32 -s -e'])

    def test_build_target_alias_appends_variant_config_and_builds_physical_target(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root_dir = Path(tmpdir)
            builder_dir = root_dir / "builder"
            config_dir = builder_dir / "configs"
            config_dir.mkdir(parents=True)
            (config_dir / "defconfig.esp32s3").write_text("CONFIG_BT_ENABLED=n\n", encoding="utf-8")
            patch_dir = root_dir / "patches" / "esp32-arduino-lib-builder" / "configs"
            patch_dir.mkdir(parents=True)
            (patch_dir / "defconfig.esp32s3_2.append").write_text(
                "# myLibBuilder variant config: esp32s3_2\nCONFIG_SPIRAM_RODATA=y\n",
                encoding="utf-8",
            )

            submodules = dict(run.SUBMODULES)
            submodules["esp32-arduino-lib-builder"] = builder_dir
            submodules["esp-idf"] = builder_dir / "esp-idf"

            with mock.patch.object(run, "SUBMODULES", submodules), \
                 mock.patch.object(run, "PATCHES_ROOT", root_dir / "patches"), \
                 mock.patch.object(run, "ensure_system_dependencies"), \
                 mock.patch.object(run, "ensure_idf_environment"), \
                 mock.patch.object(run.subprocess, "run") as subprocess_run:
                build_target("esp32s3_2")

            subprocess_run.assert_called_once()
            self.assertEqual(subprocess_run.call_args.args[0], ["bash", "-c", 'source "$IDF_PATH/export.sh" >/dev/null && exec bash build.sh -t esp32s3 -s -e'])
            self.assertEqual(
                (config_dir / "defconfig.esp32s3").read_text(encoding="utf-8"),
                "CONFIG_BT_ENABLED=n\n# myLibBuilder variant config: esp32s3_2\nCONFIG_SPIRAM_RODATA=y\n",
            )

    def test_physical_target_for_maps_esp32s3_2_to_esp32s3(self):
        self.assertEqual(physical_target_for("esp32s3_2"), "esp32s3")
        self.assertEqual(physical_target_for("esp32"), "esp32")

    def test_esp32s31_is_an_available_physical_target(self):
        self.assertIn("esp32s31", run.TARGETS)
        self.assertEqual(physical_target_for("esp32s31"), "esp32s31")

    def test_openthread_targets_disable_thread_features(self):
        required_config = {
            "CONFIG_ENABLE_MATTER_OVER_THREAD=n",
            "CONFIG_OPENTHREAD_ENABLED=n",
        }
        config_dir = run.ROOT / "patches" / "esp32-arduino-lib-builder" / "configs"
        common_config = (config_dir / "defconfig.common.append").read_text(encoding="utf-8")
        self.assertTrue(required_config.issubset(common_config.splitlines()))

        for target in ("esp32c5", "esp32c5_mot", "esp32s31", "esp32c6", "esp32h2", "esp32c61"):
            with self.subTest(target=target):
                config = (config_dir / f"defconfig.{target}.append").read_text(encoding="utf-8")
                self.assertTrue(required_config.issubset(config.splitlines()))

    def test_matter_and_openthread_are_excluded_from_build_graph(self):
        builder_manifest_patch = (
            run.ROOT
            / "patches"
            / "esp32-arduino-lib-builder"
            / "main"
            / "idf_component.yml.diff"
        ).read_text(encoding="utf-8")
        arduino_cmake_patch = (
            run.ROOT / "patches" / "arduino-esp32" / "CMakeLists.txt.diff"
        ).read_text(encoding="utf-8")
        builds_patch = (
            run.ROOT
            / "patches"
            / "esp32-arduino-lib-builder"
            / "configs"
            / "builds.json.diff"
        ).read_text(encoding="utf-8")
        builder_cmake_patch = (
            run.ROOT
            / "patches"
            / "esp32-arduino-lib-builder"
            / "CMakeLists.txt.diff"
        ).read_text(encoding="utf-8")

        self.assertIn("-  espressif/esp_matter:", builder_manifest_patch)
        self.assertIn("+set(EXCLUDE_COMPONENTS openthread espressif__esp_matter)", builder_cmake_patch)
        self.assertIn('if(libname STREQUAL "Matter" OR libname STREQUAL "OpenThread")', arduino_cmake_patch)
        self.assertIn("list(APPEND requires openthread)", arduino_cmake_patch)
        self.assertIn("-\t\t\t\"matter_harvest\": {", builds_patch)

    def test_postprocess_variant_artifacts_renames_archive_and_internal_target_dir(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root_dir = Path(tmpdir)
            builder_dir = root_dir / "builder"
            dist_dir = builder_dir / "dist"
            dist_dir.mkdir(parents=True)
            archive = dist_dir / "arduino-esp32-libs-esp32s3-v5.5.4-test.tar.gz"
            payload = root_dir / "payload"
            target_dir = payload / "tools" / "esp32-arduino-libs" / "esp32s3"
            target_dir.mkdir(parents=True)
            (target_dir / "sdkconfig").write_text("CONFIG_SPIRAM_RODATA=y\n", encoding="utf-8")
            (target_dir / "pioarduino-build.py").write_text(
                'build_mcu = board_config.get("build.mcu", "").lower()\n'
                'CPPPATH=[join(FRAMEWORK_SDK_DIR, "esp32s3", "include"), join(FRAMEWORK_SDK_DIR, "esp32s3", "include", "soc", "esp32s3")]\n',
                encoding="utf-8",
            )
            with tarfile.open(archive, "w:gz") as tar:
                tar.add(payload / "tools", arcname="tools")

            submodules = dict(run.SUBMODULES)
            submodules["esp32-arduino-lib-builder"] = builder_dir

            with mock.patch.object(run, "SUBMODULES", submodules):
                postprocess_variant_artifacts("esp32s3_2", {})

            variant_archive = dist_dir / "arduino-esp32-libs-esp32s3_2-v5.5.4-test.tar.gz"
            self.assertFalse(archive.exists())
            self.assertTrue(variant_archive.exists())
            with tarfile.open(variant_archive, "r:gz") as tar:
                names = tar.getnames()
                pioarduino_build = tar.extractfile("tools/esp32-arduino-libs/esp32s3_2/pioarduino-build.py").read().decode("utf-8")
            self.assertIn("tools/esp32-arduino-libs/esp32s3_2/sdkconfig", names)
            self.assertNotIn("tools/esp32-arduino-libs/esp32s3/sdkconfig", names)
            self.assertIn('build_mcu = {"esp32s3_2": "esp32s3"}.get(build_mcu, build_mcu)', pioarduino_build)
            self.assertIn('join(FRAMEWORK_SDK_DIR, "esp32s3_2", "include")', pioarduino_build)
            self.assertIn('join(FRAMEWORK_SDK_DIR, "esp32s3_2", "include", "soc", "esp32s3")', pioarduino_build)

    def test_build_target_without_target_lets_build_sh_build_all_envs(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            builder_dir = Path(tmpdir)
            submodules = dict(run.SUBMODULES)
            submodules["esp32-arduino-lib-builder"] = builder_dir
            submodules["esp-idf"] = builder_dir / "esp-idf"

            with mock.patch.object(run, "SUBMODULES", submodules), \
                 mock.patch.object(run, "ensure_system_dependencies"), \
                 mock.patch.object(run, "ensure_idf_environment"), \
                 mock.patch.object(run.subprocess, "run") as subprocess_run:
                build_target()

            subprocess_run.assert_called_once()
            self.assertEqual(subprocess_run.call_args.args[0], ["bash", "-c", 'source "$IDF_PATH/export.sh" >/dev/null && exec bash build.sh -s -e'])


if __name__ == "__main__":
    unittest.main()
