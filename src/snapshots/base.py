"""
Base interface for snapshot implementations.

Defines the common interface that all snapshot modes must implement.
"""

from __future__ import annotations

import asyncio
import os
import shutil
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Optional, Dict, Any, List

from src.utils.logger import get_logger

logger = get_logger(__name__)

SNAPSHOT_EXCLUDE_PATTERNS = [
    "*/run/",
    "*/run/node_cli",
    "*/run/*.pid",
    "*/mdbx.lck",
]


class BaseSnapshot(ABC):
    """
    Abstract base class for snapshot implementations.
    
    All snapshot modes (recreate, filesystem, squashfs) inherit from this
    and implement the required methods.
    """
    
    def __init__(self, base_path: Path, config: Dict[str, Any], compose_manager=None):
        """
        Initialize snapshot handler.
        
        Args:
            base_path: Base path to stage-env directory
            config: Configuration dictionary
            compose_manager: Optional DockerComposeManager for container operations
        """
        self.base_path = base_path
        self.config = config
        self.compose_manager = compose_manager
        
        cache_dir = config.get('cache_dir', '../../cache')
        self.cache_path = (base_path / cache_dir).resolve()
        
        snapshots_dir = config.get('snapshots_dir', '../../cache/snapshots')
        self.snapshots_path = (base_path / snapshots_dir).resolve()
        self.snapshots_path.mkdir(parents=True, exist_ok=True)
        
        logger.debug("snapshot_handler_initialized",
                    type=self.__class__.__name__,
                    cache_path=str(self.cache_path),
                    snapshots_path=str(self.snapshots_path))

    async def _docker_root_shell(self, shell_cmd: str) -> bool:
        """Run a shell command as root in a throwaway container over cache."""
        if not shutil.which("docker"):
            return False
        proc = await asyncio.create_subprocess_exec(
            "docker", "run", "--rm",
            "-v", f"{self.cache_path}:/cache",
            "alpine", "sh", "-c", shell_cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        _, stderr = await proc.communicate()
        if proc.returncode != 0:
            logger.warning("docker_helper_failed",
                           command=shell_cmd[:120],
                           error=stderr.decode(errors="replace")[:400])
            return False
        return True

    async def prepare_cache_access(self, relative_paths: Optional[List[str]] = None) -> None:
        """Give the host user ownership of cache trees written by root containers.

        Node containers run as root in bind mounts and create mode-700
        directories under cache/data.  The host-side snapshot/verification
        code cannot descend into them without fixing ownership first.
        """
        rel_paths = relative_paths or ["data", "configs"]
        uid, gid = os.getuid(), os.getgid()
        paths = " ".join(f"/cache/{rel}" for rel in rel_paths)
        if await self._docker_root_shell(f"chown -R {uid}:{gid} {paths}"):
            return
        # Best-effort fallback for non-root-owned files (e.g. no docker)
        for rel in rel_paths:
            target = self.cache_path / rel
            if not target.exists():
                continue
            try:
                if target.is_dir():
                    for root, dirs, files in os.walk(target):
                        os.chown(root, uid, gid)
                        for name in dirs + files:
                            try:
                                os.chown(os.path.join(root, name), uid, gid)
                            except OSError:
                                pass
                else:
                    os.chown(target, uid, gid)
            except OSError as exc:
                logger.debug("chown_fallback_failed", path=str(target), error=str(exc))

    @abstractmethod
    async def create(self, name: str, extra_metadata: Optional[Dict[str, Any]] = None, clone_images: dict | None = None) -> bool:
        """
        Create a snapshot.

        Args:
            name: Snapshot name
            extra_metadata: Optional dict to merge into snapshot metadata (e.g. emission_hash)
            clone_images: Optional mapping {source_service: [target_services]}

        Returns:
            True if successful
        """
        pass
    
    @abstractmethod
    async def restore(self, name: str) -> bool:
        """Restore from snapshot."""
        pass
    
    @abstractmethod
    async def delete(self, name: str) -> bool:
        """Delete a snapshot."""
        pass
    
    @abstractmethod
    async def list(self) -> List[str]:
        """List available snapshots."""
        pass

    @abstractmethod
    def exists(self, name: str) -> bool:
        """Check whether a named snapshot exists."""
        pass
    
    def get_info(self, name: str) -> Optional[Dict[str, Any]]:
        """Get snapshot information."""
        snapshot_path = self.snapshots_path / name
        if not snapshot_path.exists():
            return None
        
        return {
            "name": name,
            "path": str(snapshot_path),
            "exists": snapshot_path.exists(),
            "type": self.__class__.__name__,
        }
    
    def get_data_dirs(self) -> List[Path]:
        """Get list of data directories to snapshot."""
        data_path = self.cache_path / "data"
        if not data_path.exists():
            return []
        return [d for d in data_path.iterdir() if d.is_dir()]

    def get_config_dirs(self) -> List[Path]:
        """Get list of config directories to snapshot."""
        configs_path = self.cache_path / "configs"
        if not configs_path.exists():
            return []
        return [d for d in configs_path.iterdir() if d.is_dir()]
