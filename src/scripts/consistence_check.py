#!/usr/bin/env python3
import argparse
import argcomplete

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


from lib.cpigdb import CPigDb
from lib.config import Config
from lib.logger import get_logger

FUNCTION_NAME = "consistence_check"


def log(message, severity="info"):
    get_logger().log(message, severity=severity, source=FUNCTION_NAME)

# Library functions



def get_stats(db:CPigDb, b_info:bool = True, b_verbose:bool = False):
    d_stats = db.get_stats()
    if not d_stats:
        if b_info:
            log("Failed to retrieve statistics.", severity="error")
        return {}
    # print beauty d_stats
    if b_info:
        for key, value in d_stats.items():
            log(f"{key}: {value}", severity="info")
    return d_stats

def get_unregistered_files(db:CPigDb, b_info = True, b_verbose = False):
    unregistered_files = db.get_unregistered_files()
    if not unregistered_files:
        if b_info:
            log("No unregistered files found.", severity="info")
        return []
    
    # print info unregistered files
    if b_info:
        log(f"{len(unregistered_files)} unregistered files found.", severity="warning")
        
    if b_verbose:
        if unregistered_files:
            log("Unregistered files:", severity="info")
            for file in unregistered_files:
                log(f" - {file}", severity="debug")
        else:
            log("No unregistered files found.", severity="info")
    return unregistered_files

def get_double_files(db:CPigDb, b_info= True, b_verbose = False):
    double_files = db.find_doubles_by_md5()
    if not double_files:
        if b_info:
            log("No double files found.", severity="info")
        return []
    
    if b_info:
        log(f"{len(double_files)} double files found.", severity="warning")
    
    if b_verbose:
        for file in double_files:
            log(str(file), severity="debug")
            
    return double_files

def delete_double_files(db:CPigDb, b_info= True, b_verbose = False):
    double_files = db.find_doubles_by_md5()
    if not double_files:
        if b_info:
            log("No double files found.", severity="info")
        return []
    
    count_double_files = sum(len(paths) - 1 for _, paths in double_files if paths)
    if b_info:
        log(f"{count_double_files} double files found.", severity="warning")
    
    deleted_files = 0
    for file_found in double_files:
        md5 = file_found[0]
        paths = file_found[1]
        if not paths:
            continue
        # keep the first-registered path, delete the rest
        keep = paths[0]
        for path in paths:
            if path == keep:
                continue
            deleted_files += 1
            log(f"Delete file({deleted_files}/{count_double_files}): {path} with md5: {md5}", severity="warning")
            if not db.delete_file_entry(md5, path):
                log(f"Failed to delete entry: {path}", severity="error")

# script functions

def main():
    args = parse_args()

    # Handle configuration
    config = Config(args.config)
    config.ensure_file()

    db = CPigDb(config.get_db_path(), config.get_images_path())
    if db.get_error() != db.ERROR_STAT_NONE:
        log(f"Error opening database: {db.get_error()}", severity="error")
        return

    # Schema stand check
    schema_status = db.get_schema_status()
    if not schema_status["ok"]:
        if args.repair:
            log("Database schema is outdated. Repairing...", severity="warning")
            if db.repair_schema():
                log("Database schema repaired to the current stand.", severity="success")
            else:
                log("Schema repair failed.", severity="error")
                return
        else:
            log(f"Database schema is outdated: {'; '.join(schema_status['issues'])}", severity="error")
            log("Run with --repair to bring the database up to stand.", severity="warning")
            return

    if not db.consistency_check():
        log(f"Database consistency check failed {db.get_error()}.", severity="error")
    else:
        log("Database is consistent.", severity="success")
    
    if args.get_stats:
        get_stats(db, b_verbose=args.verbose)
    
    if args.get_unregistered_files:
        get_unregistered_files(db, b_verbose=args.verbose)
    
    if args.check_doubles:
        get_double_files(db, b_verbose=args.verbose)
        
    if args.delete_doubles:
        delete_double_files(db, b_verbose=args.verbose)


def parse_args():
    parser = argparse.ArgumentParser(description="Check database consistency.")
    parser.add_argument("-v", "--verbose", action="store_true", help="verbose")
    parser.add_argument("--get-stats", action="store_true", help="Get database statistics.")
    parser.add_argument("--repair", action="store_true", help="Repair the database schema to the current stand.")
    parser.add_argument("--get-unregistered-files", action="store_true", help="Get unregistered files.") 
    parser.add_argument("--check-doubles", action="store_true", help="Check for doubles") 
    parser.add_argument("--delete-doubles", action="store_true", help="Generate a delete script for doubles") 
    parser.add_argument('--config', default=Config.default_config_path(), type=str, help='Path to configuration file')
    
    argcomplete.autocomplete(parser)
    return parser.parse_args()

            
if __name__ == "__main__":
    main()