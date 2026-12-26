<?php

/**
 * @return array<string>
 */
function takesAnInt(int $i) {
    return [$i, "hello"];
}

// This comment is longer than the 120 characters recommended by PSR-12: it is a warning and not an error for the PHP code sniffer
$data = [ "some text", 5 ];
takesAnInt($data[0]);

$condition = rand(0, 5);
iff ($condition) {
} elseif ($condition) {}
