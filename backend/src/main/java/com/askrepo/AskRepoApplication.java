package com.askrepo;

import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;
import org.springframework.boot.context.properties.ConfigurationPropertiesScan;

@SpringBootApplication
@ConfigurationPropertiesScan
public class AskRepoApplication {

    public static void main(String[] args) {
        SpringApplication.run(AskRepoApplication.class, args);
    }
}
