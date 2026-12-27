rule all:
    input:
        file2='result2.txt',

rule other_simulation:
    output:
        file2="result2.txt"
    shell:
        """
        touch {output}
        """
