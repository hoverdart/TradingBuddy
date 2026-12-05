"""Signed research drafts and operator-selected OpenSSH verification."""

import subprocess
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from pydantic import BaseModel, ConfigDict

from tradingbuddy.data.access import _check

NAMESPACE = "tradingbuddy-research-proposal-v1"


class ProposalRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


def verified_proposal(
    proposal_path: Path, signature_path: Path, allowed_signers_path: Path, principal: str
) -> tuple[bytes, dict]:
    """Verify the same bytes that are parsed and bound into the review receipt."""
    proposal = _check(proposal_path, collection=True).read_bytes()
    signature = _check(signature_path, collection=True).read_bytes()
    allowed_signers = _check(allowed_signers_path, collection=True).read_bytes()
    with TemporaryDirectory(prefix="tradingbuddy-proposal-") as temporary:
        folder = Path(temporary)
        signature_copy = folder / "signature"
        signers_copy = folder / "allowed_signers"
        signature_copy.write_bytes(signature)
        signers_copy.write_bytes(allowed_signers)
        result = subprocess.run(
            [
                "ssh-keygen",
                "-Y",
                "verify",
                "-f",
                str(signers_copy),
                "-I",
                principal,
                "-n",
                NAMESPACE,
                "-s",
                str(signature_copy),
            ],
            input=proposal,
            capture_output=True,
            check=False,
            timeout=10,
        )
    if result.returncode != 0:
        raise ValueError(
            "Proposal signature did not verify for the selected principal and trust file"
        )
    return proposal, {
        "proposal_sha256": sha256(proposal).hexdigest(),
        "signature_sha256": sha256(signature).hexdigest(),
        "allowed_signers_sha256": sha256(allowed_signers).hexdigest(),
        "principal": principal,
        "namespace": NAMESPACE,
    }
