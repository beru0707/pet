"""Điểm vào: chạy được trên máy (python main.py) và trên web (pygbag)."""
import asyncio
import pygame
from petgame.game import Game


async def main():
    pygame.init()
    game = Game()
    clock = pygame.time.Clock()
    running = True
    while running:
        dt = min(clock.tick(60) / 1000.0, 0.05)
        for e in pygame.event.get():
            if e.type == pygame.QUIT:
                game.persist(); running = False
            else:
                game.event(e)
        game.update(dt)
        game.draw()
        pygame.display.flip()
        await asyncio.sleep(0)   # bắt buộc cho pygbag


asyncio.run(main())
