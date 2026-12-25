#!/usr/bin/env python3

##############################################################################
# Configuration management for Photo Tools application.
# This module defines a singleton Config class that handles loading,
# saving, and validating application configuration from a JSON file.
#
# For test and debugging purposes, the script can be run directly to
# create a default configuration file or print the current configuration.
##############################################################################

import json
import os
import argparse
import argcomplete
import sys
from typing import Optional
from lib.csingleton import CSingletonMeta

class Config(metaclass = CSingletonMeta):
    KEY_DB_PATH = "db_path"
    KEY_IMAGES_PATH = "images_path"
    KEY_IMAGE_EXTENSIONS = "image_extensions"
    VAL_DEFAULT_DB_PATH = "./cpig_database.db"
    VAL_DEFAULT_IMAGES_PATH = None

    @classmethod
    def default_config_dir(cls) -> str:
        """Default directory for the configuration file."""
        return os.path.join(os.path.expanduser("~"), ".config", "photo-tools")

    @classmethod
    def default_config_path(cls) -> str:
        """Default path of the configuration file."""
        return os.path.join(cls.default_config_dir(), "config.json")
    VAL_DEFAULT_IMAGE_EXTENSIONS = [".jpg", ".jpeg", ".png", ".bmp", ".gif"]
        
    """Configuration holder (singleton).

    Creating Config() multiple times returns the same instance. The first
    instantiation runs the normal initialization (optionally loading the
    provided config file). Subsequent instantiations return the same object
    and do not re-run __init__.
    """
    def __init__(self, path2config: Optional[str] = None):
        # __init__ will only run once for the singleton instance. If you need
        # to reload a different config file later, call load_config(...) on
        # the returned instance.
        self.load_successful: Optional[bool] = None
        if path2config is None:
            self.make_default_config()
        else:
            # accept an optional path to the config file
            self.load_config(path2config)

    def make_default_config(self) -> None:
        """Create default configuration (in-memory; does not write a file)."""
        if getattr(self, "path_to_cfg", None) is None:
            self.path_to_cfg = self.default_config_path()
        self.db_path = os.path.abspath(self.VAL_DEFAULT_DB_PATH)
        self.images_path = self.VAL_DEFAULT_IMAGES_PATH
        self.image_extensions = self.VAL_DEFAULT_IMAGE_EXTENSIONS
        self.settings = {
            self.KEY_DB_PATH: self.db_path,
            self.KEY_IMAGES_PATH: self.images_path,
            self.KEY_IMAGE_EXTENSIONS: self.image_extensions,
        }
        self.load_successful = None

    def save_config(self, overwrite: bool = True) -> None:
        """Save the config, optionally refusing to replace an existing file."""
        self.__update_setting__()
        if not os.path.isabs(self.path_to_cfg) or not self.check_config():
            raise ValueError("Configuration paths must be absolute and settings valid.")
        os.makedirs(os.path.dirname(self.path_to_cfg), exist_ok=True)
        mode = 'w' if overwrite else 'x'
        with open(self.path_to_cfg, mode) as config_file:
            json.dump(self.settings, config_file, indent=4)
        print(f"Configuration saved to {self.path_to_cfg}.")

    def load_config(self, path2config: Optional[str] = None) -> bool:
        """Load configuration from json file.

        If path2config is provided, set it as the config file path before
        attempting to load. Falls back to default values when the file is
        missing or invalid. Check the return value or ``load_successful``
        before using fallback values.
        """
        if path2config is not None:
            self.path_to_cfg = path2config

        self.load_successful = False
        if not os.path.exists(self.path_to_cfg):
            print(f"Configuration file {self.path_to_cfg} not found. Using defaults.")
            self._apply_defaults()
            return False
        try:
            with open(self.path_to_cfg, 'r') as config_file:
                self.settings = json.load(config_file)
        except (json.JSONDecodeError, IOError):
            print(f"Error loading configuration from {self.path_to_cfg}. Using defaults.")
            self._apply_defaults()
            return False

        if not self.check_config():
            print(f"Configuration in {self.path_to_cfg} is invalid. Using defaults.")
            self._apply_defaults()
            return False

        self.db_path = self.settings.get("db_path", None)
        self.images_path = self.settings.get(self.KEY_IMAGES_PATH, None)
        self.image_extensions = self.settings.get("image_extensions", [])

        self.load_successful = True
        return True

    def _apply_defaults(self) -> None:
        """Reset settings to the built-in defaults."""
        self.db_path = os.path.abspath(self.VAL_DEFAULT_DB_PATH)
        self.images_path = self.VAL_DEFAULT_IMAGES_PATH
        self.image_extensions = list(self.VAL_DEFAULT_IMAGE_EXTENSIONS)
        self.settings = {
            self.KEY_DB_PATH: self.db_path,
            self.KEY_IMAGES_PATH: self.images_path,
            self.KEY_IMAGE_EXTENSIONS: self.image_extensions,
        }

    # Configuration Validation
    def check_config(self) -> bool:
        """Check if all required settings are present."""
        settings = getattr(self, "settings", None)
        if not isinstance(settings, dict):
            return False
        db_path = settings.get(self.KEY_DB_PATH)
        if not isinstance(db_path, str) or not os.path.isabs(db_path):
            return False
        image_extensions = settings.get(self.KEY_IMAGE_EXTENSIONS)
        if not isinstance(image_extensions, list) or not all(
            isinstance(extension, str) for extension in image_extensions
        ):
            return False
        images_path = settings.get(self.KEY_IMAGES_PATH)
        if not self._is_valid_images_path(images_path):
            return False
        return True

    @staticmethod
    def _is_valid_images_path(value) -> bool:
        return value is None or (
            isinstance(value, str)
            and bool(value.strip())
            and os.path.isabs(value)
        )

    @classmethod
    def load_existing(cls, path: str) -> "Config":
        """Load an existing config with absolute paths, without creating defaults."""
        if not isinstance(path, str) or not os.path.isabs(path):
            raise ValueError("Configuration path must be absolute.")
        if not os.path.isfile(path):
            raise FileNotFoundError(path)

        config = cls()
        if not config.load_config(path):
            raise ValueError("Configuration is invalid.")
        return config

    def __update_setting__(self) -> None:
        """Update a configuration setting and reflect it in the settings dict."""
        self.settings[self.KEY_DB_PATH] = self.db_path
        self.settings[self.KEY_IMAGES_PATH] = self.images_path
        self.settings[self.KEY_IMAGE_EXTENSIONS] = self.image_extensions
                
    def print_config(self) -> None:
        """Print current configuration to console."""
        print("Current Configuration:")
        print (f"   path_to_cfg: {self.path_to_cfg}")
        print (f"   db_path: {self.db_path}")
        print (f"   images_path: {self.images_path}")
        print (f"   image_extensions: {self.image_extensions}")

    def ensure_file(self) -> "Config":
        """Create a default config only when this method is explicitly called."""
        if not os.path.exists(self.path_to_cfg):
            self.make_default_config()
            self.save_config()
        elif self.load_successful is False:
            raise ValueError(
                f"Configuration file {self.path_to_cfg} is invalid; "
                "refusing to continue with default values."
            )
        return self

    # Getter Methods
    def get_db_path(self) -> str:
        '''return the database path from the configuration'''
        return self.db_path

    def get_image_extensions(self) -> list:
        '''return the list of image extensions from the configuration'''
        return self.image_extensions

    def get_images_path(self) -> Optional[str]:
        '''return the separately configured photo root, or None for legacy mode'''
        return self.images_path

# Script entry point
def main():
    '''Configuration script for Photo Tools application.'''
    args = parse_args()
    
    if args.create:
        print(f"Creating default configuration {args.config}...")
        if os.path.exists(args.config):
            print("Configuration already exists; refusing to overwrite it.", file=sys.stderr)
            return 2
        config = Config()
        config.path_to_cfg = args.config
        config.make_default_config()
        config.db_path = args.db_path
        if args.images_path is not None:
            print(f"Setting photo root {args.images_path}...")
            config.images_path = args.images_path
        try:
            config.save_config()
        except (OSError, ValueError) as error:
            print(f"Failed to create configuration: {error}", file=sys.stderr)
            return 4
        config.print_config()
        return 0
    
    if args.config:
        print(f"Loading configuration from {args.config}...")
        try:
            config = Config.load_existing(args.config)
        except (FileNotFoundError, ValueError) as error:
            print(f"Failed to load configuration: {error}", file=sys.stderr)
            return 2
        config.print_config()
        return 0
    return 2
            
def parse_args():
    '''Parse command line arguments for configuration script.'''
    parser = argparse.ArgumentParser(description="Photo Tools Configuration")
    parser.add_argument('--config', required=True, type=_absolute_path, help='Absolute path to configuration file')
    parser.add_argument('--create', action='store_true', help='Create default configuration file')
    parser.add_argument("--db-path", type=_absolute_path, help="Absolute path to the database file.")
    parser.add_argument("--images-path", type=_absolute_path, help="Absolute path to the photo root.")

    argcomplete.autocomplete(parser)
    args = parser.parse_args()
    if args.create and not args.db_path:
        parser.error("--db-path is required with --create.")
    if not args.create and (args.db_path is not None or args.images_path is not None):
        parser.error("--db-path and --images-path are only valid with --create.")
    return args


def _absolute_path(value):
    if not os.path.isabs(value):
        raise argparse.ArgumentTypeError("Path must be absolute.")
    return value
    
if __name__ == "__main__":
    raise SystemExit(main())