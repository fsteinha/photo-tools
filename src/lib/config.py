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
from typing import Optional
from lib.csingleton import CSingletonMeta

class Config(metaclass = CSingletonMeta):
    KEY_DB_PATH = "db_path"
    KEY_IMAGE_EXTENSIONS = "image_extensions"
    VAL_DEFAULT_DB_PATH = "./cpig_database.db"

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
        if path2config is None:
            self.make_default_config()
        else:
            # accept an optional path to the config file
            self.load_config(path2config)

    def make_default_config(self) -> None:
        """Create default configuration (in-memory; does not write a file)."""
        if getattr(self, "path_to_cfg", None) is None:
            self.path_to_cfg = self.default_config_path()
        self.db_path = self.VAL_DEFAULT_DB_PATH
        self.image_extensions = self.VAL_DEFAULT_IMAGE_EXTENSIONS
        self.settings = {
            "db_path": self.db_path,
            "image_extensions": self.image_extensions,
        }

    def save_config(self) -> None:
        """Save configuration to json file, creating parent directories if needed."""
        self.__update_setting__()
        os.makedirs(os.path.dirname(self.path_to_cfg), exist_ok=True)
        with open(self.path_to_cfg, 'w') as config_file:
            json.dump(self.settings, config_file, indent=4)
        print(f"Configuration saved to {self.path_to_cfg}.")
        config_file.close()

    def load_config(self, path2config: Optional[str] = None) -> bool:
        """Load configuration from json file.

        If path2config is provided, set it as the config file path before
        attempting to load. Falls back to default values when the file is
        missing or invalid, so that get_db_path() is always usable.
        """
        if path2config is not None:
            self.path_to_cfg = path2config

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
        self.image_extensions = self.settings.get("image_extensions", [])

        return True

    def _apply_defaults(self) -> None:
        """Reset settings to the built-in defaults."""
        self.db_path = self.VAL_DEFAULT_DB_PATH
        self.image_extensions = list(self.VAL_DEFAULT_IMAGE_EXTENSIONS)
        self.settings = {
            "db_path": self.db_path,
            "image_extensions": self.image_extensions,
        }

    # Configuration Validation
    def check_config(self) -> bool:
        """Check if all required settings are present."""
        if getattr(self, 'settings', None) is None:
            return False
        if self.settings.get("db_path", None) is None:
            return False
        if self.settings.get("image_extensions", None) is None:
            return False
        return True

    def __update_setting__(self) -> None:
        """Update a configuration setting and reflect it in the settings dict."""
        self.settings[self.KEY_DB_PATH] = self.db_path
        self.settings[self.KEY_IMAGE_EXTENSIONS] = self.image_extensions
                
    def print_config(self) -> None:
        """Print current configuration to console."""
        print("Current Configuration:")
        print (f"   path_to_cfg: {self.path_to_cfg}")
        print (f"   db_path: {self.db_path}")
        print (f"   image_extensions: {self.image_extensions}")

    def ensure_file(self) -> "Config":
        """Make sure the config file exists; create it with defaults if missing.

        This is the entry point used by the tool scripts: the config file is
        created in the default location (``~/.config/photo-tools/config.json``)
        or at the path given via the ``--config`` argument.
        """
        if not os.path.exists(self.path_to_cfg):
            self.make_default_config()
            self.save_config()
        return self

    # Getter Methods
    def get_db_path(self) -> str:
        '''return the database path from the configuration'''
        return self.db_path

    def get_image_extensions(self) -> list:
        '''return the list of image extensions from the configuration'''
        return self.image_extensions

# Script entry point
def main():
    '''Configuration script for Photo Tools application.'''
    args = parse_args()
    
    if args.create:
        print(f"Creating default configuration {args.config}...")
        config = Config(args.config)
        config.make_default_config()
        if args.db_path:
            print(f"Setting database path {args.db_path}...")
            config.db_path = args.db_path
        config.save_config()
        config.print_config()
        exit(0)
    
    if args.config: 
        print(f"Loading configuration from {args.config}...")
        config = Config(args.config)
        config.ensure_file()
        config.print_config()
        exit(0)
    
    print("No action specified. Use --config and/or --make_default with --db-path.")
            
def parse_args():
    '''Parse command line arguments for configuration script.'''
    parser = argparse.ArgumentParser(description="Photo Tools Configuration")
    parser.add_argument('--config', default=Config.default_config_path(), type=str, help='Path to configuration file (default: %(default)s)')
    parser.add_argument('--create', action='store_true', help='Create default configuration file')
    parser.add_argument("--db-path", help="Path to the database file.")

    argcomplete.autocomplete(parser)

    return parser.parse_args()
    
if __name__ == "__main__":
    main()