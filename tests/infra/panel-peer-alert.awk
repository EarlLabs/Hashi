# OpenSSL s_client -msg prints a direction header followed by the alert bytes.
/^<<< .* Alert \[length 0002\]/ {
    if (getline && NF == 2 && $1 == "02" && $2 ~ /^(2a|2b|2c|2d|2e|30|74)$/)
        rejected = 1
}
END { exit !rejected }
