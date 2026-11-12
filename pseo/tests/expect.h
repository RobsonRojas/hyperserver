#pragma once
#include <cstdio>
inline int g_failures = 0;
#define EXPECT_TRUE(cond) do { if (!(cond)) { std::fprintf(stderr, "%s:%d: expected true: %s\n", __FILE__, __LINE__, #cond); ++g_failures; } } while (0)
#define EXPECT_EQ(a, b) do { auto _a = (a); auto _b = (b); if (!(_a == _b)) { std::fprintf(stderr, "%s:%d: %s != %s\n", __FILE__, __LINE__, #a, #b); ++g_failures; } } while (0)
