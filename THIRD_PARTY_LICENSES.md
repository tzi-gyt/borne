# Third-party licenses

The code of this repository is under the MIT license (see `LICENSE`), except for the following element.

## Mozilla certificate authorities

`std/roots.bin` comes from the list of authorities of the Mozilla project, as distributed by the `ca-certificates` package of Debian and Ubuntu. The file only keeps the digest of the name and the public key of each authority. `std/mkroots.py` generates it again.

License: Mozilla Public License 2.0, https://www.mozilla.org/MPL/2.0/
Source: https://hg.mozilla.org/projects/nss/ (file `certdata.txt`)
