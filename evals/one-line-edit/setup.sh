. "$(dirname "${BASH_SOURCE[0]}")/../prepared.sh"
prepared --goal "A page where neighbours say which parcels they keep for each other."
printf '# Parcels\n\nThe page where the neighbours say which parcels they recieve for each other. A parcel is kept for ten days.\n' > README.md
echo '<!doctype html><title>Parcels</title>' > index.html
